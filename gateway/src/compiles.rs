//! `compile_and_diff` misses answered here, in Rust, without the app (app/gateway_compiles.py).
//!
//! Agents spent most of their time waiting on compile_and_diff: a busy app made a miss wait 14 s (median) for its
//! interpreter, although the native judge scores it in milliseconds. For a function the helper holds, the app keeps a
//! judge plan (the one its own native screening uses, app/deep_judge_plan.py) with the facts it was made from, and
//! publishes it in the routes (`compiles`). Here the candidate is compiled, linked and scored with that plan
//! (deep_judge.rs `verdict_json`), and a plain miss is answered: the claim is extended and a durable record of the
//! attempt is written in one transaction behind the app's writer admission (`gateway-release:<agent>:!compile:...` in
//! the project's `settings`, which writes.rs `pending` and the app's settle/sweep treat like a release's effects), and
//! the app records the attempt from it (gateway_compiles.apply).
//!
//! The reply is shorter than the app's: the score, the saved best, the differing rows, the move-on count and the
//! revision, and a line saying what is left out (compiler warnings, the C line of each difference, repair hints).
//!
//! Everything that isn't a plain miss is the app's, with nothing written: an improvement, a tie with the best, an exact
//! match, a compile error or link problem, a repeat of a source already compiled (also one that differs only in
//! indentation), a near-match, a claim at its move-on number or past its hand-off clock, a plan whose facts moved (a
//! header, a name, the compiler, the settings, the function's row), a claim or count that moved since the routes, a
//! source naming the function by an old name, a repair note or category, and any database error.

use std::collections::HashMap;
use std::io::Read;
use std::path::Path;
use std::sync::atomic::{AtomicU8, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use rusqlite::types::ValueRef;
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::native::{lease_token, Served};

/// network.NEAR_MATCH_SCORE, HANDOFF_MINUTES
const NEAR_MATCH_SCORE: i64 = 50;
const HANDOFF_MINUTES: f64 = 45.0;
/// scoring.PENALTY_INSERTION
const PENALTY_INSERTION: i64 = 100;
/// The differing rows the reply shows; last_diff shows them all.
const SHOWN_ROWS: usize = 12;
/// The function's attempts read for a repeat that differs only in indentation.
const REPEAT_LOOKBACK: i64 = 64;
const GATE: Duration = Duration::from_secs(3);
/// gateway_compiles.KEY
const KEY: &str = "!compile:";
/// scoring.LEGEND
const LEGEND: &str = "markers: r=regalloc s=stack-offset i=operand |=different insn <=missing (target only) >=extra (yours only) o=reordered";
const NOTE: &str = "(Answered by the gateway's native judge without the app: compiler warnings, the C line of each difference and \
repair hints are left out of a plain miss. last_diff shows every row; try_local_repairs suggests repair families.)";

const PENDING: u8 = 0;
const STARTED: u8 = 1;

/// One held function's plan, as the app published it (app/gateway_compiles.py `routes`).
#[derive(Clone, Debug)]
pub struct Compile {
    pub function_id: i64,
    pub name: String,
    pub plan: String,
    pub stamp: Value,
    pub aliases: Vec<String>,
    pub max_bytes: usize,
    pub ttl: f64,
}

/// The routes' `compiles`: (helper, function name) -> its plan.
pub fn parse(value: Option<&Value>) -> HashMap<(i64, String), Compile> {
    let mut found = HashMap::new();
    let Some(helpers) = value.and_then(Value::as_object) else { return found };
    for (agent, functions) in helpers {
        let (Ok(agent), Some(functions)) = (agent.parse::<i64>(), functions.as_object()) else { continue };
        for (function, c) in functions {
            let Ok(function_id) = function.parse::<i64>() else { continue };
            let entry = (|| {
                Some(Compile {
                    function_id,
                    name: c.get("name")?.as_str()?.to_string(),
                    plan: c.get("plan")?.as_str()?.to_string(),
                    stamp: c.get("stamp")?.clone(),
                    aliases: c.get("aliases")?.as_array()?.iter().map(|a| a.as_str().map(String::from)).collect::<Option<_>>()?,
                    max_bytes: c.get("max_bytes")?.as_u64()? as usize,
                    ttl: c.get("ttl")?.as_f64()?,
                })
            })();
            if let Some(entry) = entry {
                found.insert((agent, entry.name.clone()), entry);
            }
        }
    }
    found
}

fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

fn sha_hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

/// How often each reason left a call to the app, for the gateway's stats (`compiles`).
pub fn declined(reason: &'static str) {
    static COUNTS: OnceLock<Mutex<HashMap<&'static str, u64>>> = OnceLock::new();
    *COUNTS.get_or_init(Default::default).lock().unwrap().entry(reason).or_default() += 1;
    DECLINES.get_or_init(|| COUNTS.get().unwrap());
}
static DECLINES: OnceLock<&'static Mutex<HashMap<&'static str, u64>>> = OnceLock::new();

/// The reasons counted so far.
pub fn declines() -> Value {
    DECLINES.get().map(|counts| json!(*counts.lock().unwrap())).unwrap_or_else(|| json!({}))
}

/// Loaded plans, by file (a new plan is a new file: the app stages each in a folder of its own).
fn plans() -> &'static Mutex<HashMap<String, Arc<crate::deep_judge::Shared>>> {
    static PLANS: OnceLock<Mutex<HashMap<String, Arc<crate::deep_judge::Shared>>>> = OnceLock::new();
    PLANS.get_or_init(|| Mutex::new(HashMap::new()))
}

fn judge(plan: &str, source: &str) -> Option<Value> {
    let found = plans().lock().unwrap().get(plan).cloned();
    let shared = match found {
        Some(shared) => shared,
        None => {
            let loaded = crate::deep_judge::load_shared(plan).ok()?;
            let mut map = plans().lock().unwrap();
            if map.len() >= 64 {
                map.clear();
            }
            map.entry(plan.to_string()).or_insert(loaded).clone()
        }
    };
    Some(crate::deep_judge::verdict_json(&shared, source, true))
}

/// The arguments of the one case answered here: `function` (one exact name) and `source`, nothing else.
fn arguments(arguments: &Value) -> Option<(String, String)> {
    let object = arguments.as_object()?;
    if !object.keys().all(|k| k == "function" || k == "source") {
        return None; // (a repair note, category or automation: the app records it)
    }
    let function = object.get("function")?.as_str()?;
    let source = object.get("source")?.as_str()?;
    if function.is_empty() || function != function.trim() || function.contains(',') || source.trim().is_empty() || source.contains('\0') {
        return None;
    }
    Some((function.to_string(), source.to_string()))
}

/// Python's `str.splitlines` breaks lines at these besides `\n`: a source with any is the app's (the repeat check's
/// normalisation would differ).
fn other_line_breaks(source: &str) -> bool {
    source.chars().any(|c| matches!(c, '\r' | '\u{b}' | '\u{c}' | '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}'))
}

fn py_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// network.normalized_source (for a source with only `\n` line breaks).
fn normalized(source: &str) -> String {
    let mut out = Vec::new();
    let mut continued = false;
    let mut lines: Vec<&str> = source.split('\n').collect();
    if source.ends_with('\n') {
        lines.pop(); // (splitlines gives no empty last line)
    }
    for line in lines {
        out.push(if continued { line.to_string() } else { line.trim_matches(py_space).to_string() });
        continued = line.trim_end_matches(py_space).ends_with('\\');
    }
    out.join("\n").trim_end_matches('\n').to_string()
}

fn revision(db: &Connection, kind: &str) -> rusqlite::Result<i64> {
    Ok(db
        .query_row("SELECT revision FROM read_revisions WHERE kind=?", [kind], |r| r.get::<_, i64>(0))
        .optional()?
        .unwrap_or(0))
}

/// Python's `json.dumps` of the list gateway_compiles.stamp hashes: [name, vram, size, unit, sha(target), relocs, meta].
fn stamp_of(db: &Connection, project_id: i64, function_id: i64, wanted: &Value) -> Option<bool> {
    let revisions = wanted.get("revisions")?.as_object()?;
    for (kind, value) in revisions {
        if revision(db, kind).ok()? != value.as_i64()? {
            return Some(false);
        }
    }
    let config: Option<String> = db.query_row("SELECT config FROM projects WHERE id=?", [project_id], |r| r.get(0)).optional().ok()??;
    let row = db
        .query_row(
            "SELECT name,vram,size,unit,target,relocs,meta FROM functions WHERE id=?",
            [function_id],
            |r| {
                let text = |i: usize| -> rusqlite::Result<Option<String>> { r.get::<_, Option<String>>(i) };
                let target: Option<Vec<u8>> = match r.get_ref(4)? {
                    ValueRef::Blob(b) => Some(b.to_vec()),
                    ValueRef::Null => None,
                    _ => return Ok(None),
                };
                Ok(Some((text(0)?, r.get::<_, Option<i64>>(1)?, r.get::<_, Option<i64>>(2)?, text(3)?, target, text(5)?, text(6)?)))
            },
        )
        .optional()
        .ok()???;
    let (name, vram, size, unit, target, relocs, meta) = row;
    if sha_hex(plan_config(config.as_deref(), vram)?.as_bytes()) != wanted.get("config")?.as_str()? {
        return Some(false);
    }
    let listed = json!([
        name.unwrap_or_default(),
        vram,
        size,
        unit.unwrap_or_default(),
        target.map(|t| sha_hex(&t)).unwrap_or_default(),
        relocs.unwrap_or_default(),
        meta.unwrap_or_default()
    ]);
    // (serde_json's compact text with Python's separators and ASCII escapes, as json.dumps writes it)
    let text = python_dumps(&listed)?;
    Some(sha_hex(text.as_bytes()) == wanted.get("function")?.as_str()?)
}

/// gateway_compiles.BOOKKEEPING
const BOOKKEEPING: [&str; 18] = [
    "suggestions", "range_checks", "compiler_survey", "autopilot", "measures", "legal", "spend", "progress_revision",
    "knowledge_auto", "auto_repository_sync", "auto_push", "folder_owner", "boundaries", "collab", "export",
    "project_layout", "score_commits", "unverified_function_compilers",
];

/// Every float as null (gateway_compiles._no_floats): Python and serde_json write some floats differently.
fn no_floats(value: &mut Value) {
    match value {
        Value::Number(n) if n.is_f64() => *value = Value::Null,
        Value::Array(items) => items.iter_mut().for_each(no_floats),
        Value::Object(map) => map.values_mut().for_each(no_floats),
        _ => {}
    }
}

/// gateway_compiles.plan_config: the config without its bookkeeping and other addresses' compiler profiles, as sorted
/// compact JSON (serde_json's map is sorted; Python's sort_keys orders by code point, which UTF-8's byte order keeps).
fn plan_config(text: Option<&str>, vram: Option<i64>) -> Option<String> {
    let mut config: Value = serde_json::from_str(text.unwrap_or("{}")).ok()?;
    let Some(map) = config.as_object_mut() else { return Some(text.unwrap_or("").to_string()) };
    for key in BOOKKEEPING {
        map.remove(key);
    }
    if let Some(Value::Object(profiles)) = map.get_mut("function_compilers") {
        profiles.retain(|_, p| p.is_object() && p.get("vram").and_then(Value::as_i64) == vram && vram.is_some());
    }
    no_floats(&mut config);
    serde_json::to_string(&config).ok()
}

/// `json.dumps` of a list of strings, integers and nulls: ", " between items, ASCII with \uXXXX escapes.
fn python_dumps(value: &Value) -> Option<String> {
    let items = value.as_array()?;
    let mut out = String::from("[");
    for (i, item) in items.iter().enumerate() {
        if i > 0 {
            out.push_str(", ");
        }
        match item {
            Value::Null => out.push_str("null"),
            Value::Number(n) => out.push_str(&n.to_string()),
            Value::String(s) => out.push_str(&py_json_string(s)),
            _ => return None,
        }
    }
    out.push(']');
    Some(out)
}

fn py_json_string(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 2);
    out.push('"');
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            c if (' '..='~').contains(&c) => out.push(c),
            c => {
                let mut units = [0u16; 2];
                for unit in c.encode_utf16(&mut units) {
                    out.push_str(&format!("\\u{unit:04x}"));
                }
            }
        }
    }
    out.push('"');
    out
}

/// An attempt's source: in the row, or packed in `text_payloads` (payload_storage.install). Ok(None): the attempt keeps
/// no source (older attempts are pruned to their scores), which the app's repeat check skips too; Err: one that won't
/// unpack.
fn attempt_source(text: Option<String>, hash: Option<String>, packed: Option<Vec<u8>>) -> Result<Option<String>, ()> {
    if let Some(text) = text {
        return Ok(Some(text));
    }
    let Some(packed) = packed else { return if hash.is_some() { Err(()) } else { Ok(None) } };
    let mut out = String::new();
    flate2::read::ZlibDecoder::new(packed.as_slice()).read_to_string(&mut out).map_err(|_| ())?;
    Ok(Some(out))
}

/// One of the claim's compiles, as stall_status reads it.
struct Compiled {
    id: i64,
    score: Option<i64>,
    score_before: Option<i64>,
    digest: Option<String>,
    at: f64,
}

fn integer(value: ValueRef) -> Result<Option<i64>, ()> {
    match value {
        ValueRef::Null => Ok(None),
        ValueRef::Integer(i) => Ok(Some(i)),
        _ => Err(()),
    }
}

fn moment(value: ValueRef) -> Result<f64, ()> {
    match value {
        ValueRef::Integer(i) => Ok(i as f64),
        ValueRef::Real(f) => Ok(f),
        _ => Err(()),
    }
}

fn compiled(db: &Connection, function_id: i64, agent_id: i64, claimed_at: f64) -> Option<Vec<Compiled>> {
    let mut statement = db
        .prepare("SELECT id,score,score_before,diff_digest,created_at FROM attempts WHERE function_id=? AND agent_id=? AND created_at>=? ORDER BY id")
        .ok()?;
    let found = statement
        .query_map(params![function_id, agent_id, claimed_at], |r| {
            Ok((|| {
                Some(Compiled {
                    id: r.get_ref(0).ok()?.as_i64().ok()?,
                    score: integer(r.get_ref(1).ok()?).ok()?,
                    score_before: integer(r.get_ref(2).ok()?).ok()?,
                    digest: r.get::<_, Option<String>>(3).ok()?,
                    at: moment(r.get_ref(4).ok()?).ok()?,
                })
            })())
        })
        .ok()?
        .collect::<Result<Vec<_>, _>>()
        .ok()?;
    found.into_iter().collect()
}

/// network._no_better over the claim's compiles: (the best the next compile is compared with, how many in a row didn't
/// beat it). `baseline`: the first compile's score_before, or the saved best when there is none yet (the new compile is
/// then the first, and its score_before is that best).
fn standing(rows: &[Compiled], fallback: Option<i64>) -> (Option<i64>, i64) {
    let mut best = rows.first().map_or(fallback, |r| r.score_before);
    let (mut since, mut seen) = (0i64, Vec::<String>::new());
    for row in rows {
        match row.score {
            Some(s) if best.is_none_or(|b| s < b) => {
                best = Some(s);
                since = 0;
                seen = row.digest.iter().cloned().collect();
            }
            Some(s) if Some(s) == best && row.digest.as_ref().is_some_and(|d| !seen.contains(d)) => {
                seen.push(row.digest.clone().unwrap());
                since = 0;
            }
            _ => since += 1,
        }
    }
    (best, since)
}

/// network.quiet_minutes, and the claim's best (or the inherited one) for near_match.
fn quiet(rows: &[Compiled], claimed_at: f64, baseline: Option<i64>, at: f64) -> f64 {
    let (mut best, mut last) = (baseline, if claimed_at > 0.0 { claimed_at } else { at });
    for row in rows {
        if let Some(s) = row.score {
            if best.is_none_or(|b| s < b) {
                best = Some(s);
                last = row.at;
            }
        }
    }
    ((at - last) / 60.0).max(0.0)
}

fn near_match(best: Option<i64>) -> bool {
    best.is_some_and(|b| 0 < b && b <= NEAR_MATCH_SCORE)
}

/// scoring.percent_text of a DiffResult's percent.
fn percent_text(score: i64, targets: i64) -> String {
    let max = targets.max(1) * PENALTY_INSERTION;
    let p = (100.0 * (1.0 - score as f64 / max as f64)).max(0.0);
    if p >= 100.0 {
        return "100%".into();
    }
    format!("{:.1}%", (p * 10.0).floor() / 10.0)
}

fn rows_of(reply: &Value) -> Option<Vec<(String, String, String)>> {
    reply
        .get("rows")?
        .as_array()?
        .iter()
        .map(|row| {
            let row = row.as_array()?;
            Some((row.first()?.as_str()?.to_string(), row.get(1)?.as_str()?.to_string(), row.get(2)?.as_str()?.to_string()))
        })
        .collect()
}

/// native_compile_and_diff._plain_miss, for a score above `best` (a tie is the app's: whether it is progress depends on
/// its diff, which the app digests).
fn plain_miss(reply: &Value, best: i64) -> Option<(i64, Vec<(String, String, String)>)> {
    if reply.get("result")?.as_str()? != "scored" || reply.get("exact")?.as_bool()? {
        return None;
    }
    let score = reply.get("score")?.as_i64()?;
    if score <= 0 || score <= best || reply.get("problems").is_some_and(|p| p.as_array().is_none_or(|a| !a.is_empty())) {
        return None;
    }
    let rows = rows_of(reply)?;
    if rows.is_empty() || rows.iter().all(|r| r.0 == " ") {
        return None;
    }
    Some((score, rows))
}

/// What the gateway answers, and the record the app applies; Err: why the app answers (nothing was written).
pub fn attempt(
    native: &crate::native::Native,
    connect: &dyn Fn(&str) -> Option<Arc<Mutex<Connection>>>,
    state: &AtomicU8,
    auth: &str,
    asked: &Value,
) -> Result<(Served, Value), &'static str> {
    let (routes, agent_id, agent_name, slug) = native.helper(auth, "compile_and_diff").ok_or("helper")?;
    let project = routes.projects.get(&slug).ok_or("project")?;
    let connection = connect(&project.db).ok_or("database")?;
    if project.fork || !(routes.writers.contains(&agent_id) || routes.continuing.contains_key(&agent_id)) {
        return Err("not a writer");
    }
    let (function, source) = arguments(asked).ok_or("arguments")?;
    let compile = routes.compiles.get(&(agent_id, function.clone())).ok_or("no plan")?;
    let held = routes.releases.get(&(agent_id, compile.function_id)).ok_or("not held")?;
    let saved_best = held.best.ok_or("no best")?;
    if (compile.max_bytes > 0 && source.len() > compile.max_bytes)
        || compile.aliases.iter().any(|a| source.contains(a.as_str()))
        || other_line_breaks(&source)
        || near_match(Some(saved_best))
    {
        return Err("source");
    }
    let function_id = compile.function_id;
    let mut connection = connection.lock().unwrap();
    // Before compiling: the facts the routes were built on, read again (the transaction below reads them once more).
    let facts = |db: &Connection| -> Result<(Vec<Compiled>, i64), &'static str> {
        let (claimer, claimed_at, expires_at): (i64, f64, f64) = db
            .query_row("SELECT agent_id,claimed_at,expires_at FROM claims WHERE function_id=?", [function_id], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?))
            })
            .optional()
            .ok()
            .flatten()
            .ok_or("claim")?;
        if claimer != agent_id || claimed_at != held.claimed_at || expires_at <= now() {
            return Err("claim moved");
        }
        let (status, best, name): (String, Option<i64>, String) = db
            .query_row("SELECT status,best_score,name FROM functions WHERE id=?", [function_id], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
            .optional()
            .ok()
            .flatten()
            .ok_or("function")?;
        if status != "open" || best != Some(saved_best) || name != function {
            return Err("function moved");
        }
        if !stamp_of(db, project.id, function_id, &compile.stamp).ok_or("stamp")? {
            return Err("stamp moved");
        }
        let rows = compiled(db, function_id, agent_id, claimed_at).ok_or("attempts")?;
        if rows.len() as i64 != held.compiles || rows.last().map(|r| r.id) != held.last {
            return Err("count moved");
        }
        let digest = sha_hex(source.as_bytes());
        let repeat = db
            .query_row(
                "SELECT 1 FROM main.attempts WHERE function_id=? AND agent_id=? AND COALESCE(source_digest,source_hash)=? LIMIT 1",
                params![function_id, agent_id, digest],
                |_| Ok(()),
            )
            .optional()
            .map_err(|_| "repeat")?;
        if repeat.is_some() {
            return Err("repeat");
        }
        // (a repeat that differs only in indentation is one the app's compile cache may answer without counting it)
        let mine = normalized(&source);
        let mut earlier = db
            .prepare(
                "SELECT a.source,a.source_hash,(SELECT payload FROM text_payloads WHERE hash=a.source_hash) FROM main.attempts a \
                 WHERE a.function_id=? ORDER BY a.id DESC LIMIT ?",
            )
            .map_err(|_| "earlier")?;
        let sources = earlier
            .query_map(params![function_id, REPEAT_LOOKBACK], |r| Ok(attempt_source(r.get(0)?, r.get(1)?, r.get(2)?)))
            .map_err(|_| "earlier")?
            .collect::<Result<Vec<_>, _>>()
            .map_err(|_| "earlier")?;
        for found in sources {
            let Some(found) = found.map_err(|_| "earlier source")? else { continue };
            if other_line_breaks(&found) || normalized(&found) == mine {
                return Err("respaced repeat");
            }
        }
        Ok((rows, held.after))
    };
    let (rows, after) = facts(&connection)?;
    let (running_best, since) = standing(&rows, Some(saved_best));
    let at = now();
    let claim_best = rows.iter().filter_map(|r| r.score).min();
    let baseline = rows.first().map_or(Some(saved_best), |r| r.score_before);
    let minutes = quiet(&rows, held.claimed_at, baseline, at);
    if near_match(claim_best.or(baseline))
        || ((at - held.claimed_at) / 60.0 >= HANDOFF_MINUTES && minutes >= HANDOFF_MINUTES)
        || since + 1 >= after
    {
        return Err("budget"); // (a near-match's clock, a hand-off, the move-on point: the app's words)
    }
    let reply = judge(&compile.plan, &source).ok_or("plan")?;
    let (score, diff) = plain_miss(&reply, running_best.unwrap_or(saved_best).max(saved_best)).ok_or("not a plain miss")?;
    // The point of no return: a call the caller gave up on meanwhile is not started.
    if state.compare_exchange(PENDING, STARTED, Ordering::SeqCst, Ordering::SeqCst).is_err() {
        return Err("cancelled");
    }
    let db_path = Path::new(&project.db);
    let _gate = crate::deep_records::Gate::hold_within(db_path, GATE).map_err(|_| "gate")?;
    let tx = connection.transaction_with_behavior(TransactionBehavior::Immediate).map_err(|_| "transaction")?;
    let (again, _) = facts(&tx)?;
    if again.len() != rows.len() {
        return Err("count moved");
    }
    let owed = tx
        .query_row(
            "SELECT 1 FROM settings WHERE key>=? AND key<? LIMIT 1",
            params![format!("gateway-release:{agent_id}:"), format!("gateway-release:{agent_id};")],
            |_| Ok(()),
        )
        .optional()
        .map_err(|_| "owed")?;
    if owed.is_some() {
        return Err("owed");
    }
    let context_version = context_version(&tx, project.id, function_id).ok_or("context")?;
    tx.execute("UPDATE claims SET expires_at=? WHERE function_id=? AND agent_id=?", params![at + compile.ttl, function_id, agent_id])
        .map_err(|_| "extend")?;
    let token = lease_token(&tx, function_id, project.id, &function, agent_id).ok_or("token")?;
    if token.is_empty() {
        return Err("token");
    }
    let key = format!("gateway-release:{agent_id}:{KEY}{function_id}:{}", (at * 1e6) as i64);
    let record = json!({
        "kind": "compile", "agent_id": agent_id, "agent_name": agent_name, "function": function, "function_id": function_id,
        "source": source, "score": score, "rows": diff.iter().map(|(m, t, c)| json!([m, t, c])).collect::<Vec<_>>(),
        "output": reply.get("output").cloned().unwrap_or(Value::Null), "context_version": context_version, "at": at,
    });
    tx.execute("INSERT INTO settings(key,value) VALUES(?,?)", params![key, record.to_string()]).map_err(|_| "record")?;
    tx.commit().map_err(|_| "commit")?;
    let text = render(&function, &source, &token, score, saved_best, &diff, since + 1, after);
    Ok((Served { text, agent_id, agent_name, slug }, json!({"kind": "compile", "effect": key, "function": function})))
}

/// network._context's version: the unit's latest header, else the project-wide one.
fn context_version(db: &Connection, project_id: i64, function_id: i64) -> Option<i64> {
    let unit: Option<String> = db.query_row("SELECT unit FROM functions WHERE id=?", [function_id], |r| r.get(0)).ok()?;
    let unit = unit.unwrap_or_default();
    // (context_versions is a view that unpacks each header with the app's own SQL function: its table is read)
    let table = if db
        .query_row("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_history'", [], |_| Ok(()))
        .optional()
        .ok()?
        .is_some()
    {
        "context_history"
    } else {
        "context_versions"
    };
    let latest = |unit: &str| -> Option<Option<i64>> {
        db.query_row(
            &format!("SELECT version FROM {table} WHERE project_id=? AND unit=? ORDER BY version DESC LIMIT 1"),
            params![project_id, unit],
            |r| r.get::<_, i64>(0),
        )
        .optional()
        .ok()
    };
    match latest(&unit)? {
        Some(version) => Some(version),
        None if !unit.is_empty() => latest("")?,
        None => None,
    }
}

/// The reply: compile_and_diff's for a miss, without what only the app can say.
#[allow(clippy::too_many_arguments)]
fn render(function: &str, source: &str, token: &str, score: i64, best: i64, rows: &[(String, String, String)], since: i64, after: i64) -> String {
    let revision = &sha_hex(source.as_bytes())[..20];
    let targets = rows.iter().filter(|r| !r.1.is_empty()).count() as i64;
    let yours = rows.iter().filter(|r| !r.2.is_empty()).count();
    let differing: Vec<(usize, &(String, String, String))> = rows.iter().enumerate().filter(|(_, r)| r.0 != " ").collect();
    let mut text = format!(
        "Continuation state: function={function}; revision={revision}; status=open; claim=held; claim_token={token}. Patch this revision only.\n\
         score {score} ({} match) — best so far {best}. Target {targets} insns, yours {yours}.\n\
         Saved best is {best}; this candidate is still {} points worse. Use get_candidate(base=\"saved_best\") to restore that \
         starting point, or continue a bounded exploration. Recovery above the inherited best does not reset the move-on budget.\n\
         {NOTE}\n\
         Differing rows (first {} of {}; {LEGEND}):\n",
        percent_text(score, targets),
        score - best,
        differing.len().min(SHOWN_ROWS),
        differing.len(),
    );
    for (i, (marker, target, candidate)) in differing.iter().take(SHOWN_ROWS) {
        text.push_str(&format!("[{i}] {marker} T: {target} | C: {candidate}\n"));
    }
    text.push_str("Full/paged instructions: last_diff(function, start=0, limit=40).\n\n");
    text.push_str(&format!("Move-on count: no better in {since}/{after} compiles (move on at {after}).\n"));
    text.push_str(&format!("Budget: {}/{after} without improvement remaining; Candidate revision {revision}.", after - since));
    text
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes_as_python_does() {
        assert_eq!(normalized("  int f() {\n\treturn 1;  \n}\n\n"), "int f() {\nreturn 1;\n}");
        assert_eq!(normalized("#define A \\\n   1\n"), "#define A \\\n   1");
        assert!(other_line_breaks("a\r\nb"));
        assert!(!other_line_breaks("a\nb"));
    }

    #[test]
    fn percent_never_reads_100_before_a_match() {
        assert_eq!(percent_text(1, 10_000), "99.9%");
        assert_eq!(percent_text(36872, 388), "4.9%"); // (an agent's reply: 4.9% match at 388 target instructions)
        assert_eq!(percent_text(56847, 449), "0.0%");
    }

    #[test]
    fn standing_counts_as_no_better_does() {
        let row = |score: i64, before: i64, digest: &str| Compiled {
            id: 0, score: Some(score), score_before: Some(before), digest: Some(digest.into()), at: 0.0,
        };
        // 100 inherited; 120 no better; 90 better; 90 with a new diff counts as progress; 95 no better
        let rows = [row(120, 100, "a"), row(90, 100, "b"), row(90, 100, "c"), row(95, 90, "d")];
        assert_eq!(standing(&rows, Some(100)), (Some(90), 1));
        assert_eq!(standing(&[], Some(70)), (Some(70), 0));
    }

    #[test]
    fn only_plain_arguments_are_answered() {
        assert!(arguments(&json!({"function": "f", "source": "int f(void){return 0;}"})).is_some());
        assert!(arguments(&json!({"function": "f, g", "source": "x"})).is_none());
        assert!(arguments(&json!({"function": "f", "source": "x", "repair_note": "n"})).is_none());
        assert!(arguments(&json!({"function": " f", "source": "x"})).is_none());
    }

    #[test]
    fn plan_config_is_what_python_writes() {
        // (gateway_compiles.plan_config's output for this config, written by Python)
        let config: String = serde_json::from_str(r#""{\"compiler\": {\"toolchain\": \"ido-7.1\", \"flags\": [\"-O2\", \"-G\", \"0\"], \"ro_paths\": []}, \"name\": \"Caf\\u00e9 \\u201cquotes\\u201d \\\\ \\u001f tab\\t\", \"zeta\": 1, \"Alpha\": [1, 2, {\"b\": null, \"a\": true}], \"function_compilers\": {\"1:2147483648\": {\"vram\": 2147483648, \"function\": \"f\", \"toolchain\": \"gcc\", \"flags\": [\"-O1\"]}, \"2:2147483652\": {\"vram\": 2147483652, \"function\": \"g\", \"toolchain\": \"gcc\", \"flags\": []}}, \"suggestions\": [{\"score\": 0.5}], \"spend\": {\"usd\": 1.25}, \"\\u00e9\": {\"\\u00fc\": \"\\u00df\"}}""#).unwrap();
        let python: String = serde_json::from_str(r#""{\"Alpha\":[1,2,{\"a\":true,\"b\":null}],\"compiler\":{\"flags\":[\"-O2\",\"-G\",\"0\"],\"ro_paths\":[],\"toolchain\":\"ido-7.1\"},\"function_compilers\":{\"1:2147483648\":{\"flags\":[\"-O1\"],\"function\":\"f\",\"toolchain\":\"gcc\",\"vram\":2147483648}},\"name\":\"Caf\u00e9 \u201cquotes\u201d \\\\ \\u001f tab\\t\",\"zeta\":1,\"\u00e9\":{\"\u00fc\":\"\u00df\"}}""#).unwrap();
        assert_eq!(plan_config(Some(&config), Some(2147483648)).unwrap(), python);
        let floats = r#"{"compiler": {"t": "x"}, "at": 1.5e-05, "n": [1, 2.0, {"k": 1e+16}], "export": {"t": 3.2}}"#;
        assert_eq!(plan_config(Some(floats), None).unwrap(), r#"{"at":null,"compiler":{"t":"x"},"n":[1,null,{"k":null}]}"#);
    }

    #[test]
    fn a_pruned_attempt_is_skipped_and_a_broken_one_is_not() {
        assert_eq!(attempt_source(None, None, None), Ok(None));
        assert_eq!(attempt_source(None, Some("ab".into()), None), Err(()));
        assert_eq!(attempt_source(Some("x".into()), None, None), Ok(Some("x".into())));
    }

    #[test]
    fn dumps_as_python_json() {
        assert_eq!(python_dumps(&json!(["f", 1, null, "é"])).unwrap(), "[\"f\", 1, null, \"\\u00e9\"]");
    }
}
