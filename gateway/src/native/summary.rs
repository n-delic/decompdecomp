//! get_function's default `summary` view, open functions included (app/agent_tokens.py `function_view`): the line,
//! then the hints the app adds for an open function, each reproduced from the databases the app reads them from.
//!
//! - the stub line (app/stub_candidates.py `hint`): the judge's verdict kept in `settings` for the saved best's digest;
//! - the closer attempt under another compiler profile (app/profile_attempts.py `hint`): the kept `profile_attempts`
//!   row and, in a ROM project, compiler_experiments' durable trials (app/match_brief.py `trials`, in the project's
//!   database or its `.compiler-trials.sqlite3` beside it), measured against the function's own profile
//!   (project.py `compiler_for`, from the project's settings);
//! - the neighbours' level (app/neighbour_levels.py `hint`): a clear majority of the nearest matched neighbours on
//!   another of the compiler family's levels (opt_levels.levels, which the app sends in the routes: `levels`), and
//!   what a draft at that level scored (its `reuse_trials` record). A compiler the routes don't list is the app's.
//!
//! Anything unusual (settings or records Python would read differently, raise on, or print another way) is `None`:
//! the app answers it.

use std::sync::{Arc, Mutex};

use rusqlite::types::ValueRef;
use rusqlite::{Connection, OptionalExtension};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

use super::{hex, stored_text};

/// match_brief.TRIALS: what `trials` keeps (the closer attempt reads the first).
const TRIALS: usize = 3;
/// neighbour_levels: the nearest matched functions counted, how many must agree, and on what share.
const NEAREST: i64 = 12;
const MIN_AGREE: i64 = 6;
const MAJORITY: f64 = 2.0 / 3.0;

pub(super) type Opener<'a> = &'a dyn Fn() -> Option<Arc<Mutex<Connection>>>;

/// Python's whitespace for str.split() and str.strip(): Unicode's, plus the four separators \x1c-\x1f.
fn py_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

fn py_split(text: &str) -> Vec<String> {
    text.split(py_space).filter(|s| !s.is_empty()).map(str::to_string).collect()
}

/// f"{n:,}".
fn thousands(n: i64) -> String {
    let digits = n.unsigned_abs().to_string();
    let mut out = String::new();
    for (i, c) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    if n < 0 {
        format!("-{out}")
    } else {
        out
    }
}

/// Python's truth value of a JSON value.
fn truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().is_some_and(|f| f != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// A JSON number (or bool) as Python compares it: None for anything else.
fn number(value: &Value) -> Option<f64> {
    match value {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        _ => None,
    }
}

/// Python's == between two values json.loads made. Numbers past 2**53 are left out (None: not sure).
fn py_eq(a: &Value, b: &Value) -> Option<bool> {
    Some(match (a, b) {
        (Value::Number(x), Value::Number(y)) if x.is_i64() && y.is_i64() => x.as_i64() == y.as_i64(),
        (Value::Number(_) | Value::Bool(_), Value::Number(_) | Value::Bool(_)) => {
            let (x, y) = (number(a)?, number(b)?);
            if x.abs() > 9007199254740992.0 || y.abs() > 9007199254740992.0 {
                return None;
            }
            x == y
        }
        (Value::Array(x), Value::Array(y)) => {
            if x.len() != y.len() {
                return Some(false);
            }
            for (i, j) in x.iter().zip(y) {
                if !py_eq(i, j)? {
                    return Some(false);
                }
            }
            true
        }
        (Value::Object(x), Value::Object(y)) => {
            if x.len() != y.len() {
                return Some(false);
            }
            for (key, i) in x {
                let Some(j) = y.get(key) else { return Some(false) };
                if !py_eq(i, j)? {
                    return Some(false);
                }
            }
            true
        }
        _ => a == b,
    })
}

/// `value == n` for a Python int or None (`p.get('vram') == vram`).
fn equals_int(value: Option<&Value>, n: Option<i64>) -> Option<bool> {
    match (value, n) {
        (None | Some(Value::Null), None) => Some(true),
        (None | Some(Value::Null), Some(_)) | (Some(_), None) => Some(false),
        (Some(value), Some(n)) => py_eq(value, &Value::from(n)),
    }
}

/// A function as project.py `compiler_for` reads it.
struct Place<'a> {
    name: &'a str,
    vram: Option<i64>,
    rom_offset: Option<i64>,
}

fn py_opt(n: Option<i64>) -> String {
    n.map_or("None".into(), |n| n.to_string())
}

/// Why `compiler_for` gives no profile: Python raises there (a KeyError, a TypeError), or reads the settings in a way
/// this doesn't reproduce.
#[derive(Debug, PartialEq)]
enum Why {
    Raises,
    Unsure,
}

/// `{**cfg['compiler'], 'toolchain': ..., 'flags': ...}`.
fn with_profile(cfg: &Map<String, Value>, from: &Map<String, Value>) -> Result<Value, Why> {
    let mut out = cfg.get("compiler").and_then(Value::as_object).ok_or(Why::Raises)?.clone();
    out.insert("toolchain".into(), from.get("toolchain").ok_or(Why::Raises)?.clone());
    out.insert("flags".into(), from.get("flags").ok_or(Why::Raises)?.clone());
    Ok(Value::Object(out))
}

/// project.py `compiler_for(cfg, vram, function)`: the function's own verified profile, else its range's, else the
/// project's default. A default that isn't a dict is `Raises`: every caller here reads it with `.get`.
fn compiler_for(cfg: &Map<String, Value>, vram: Option<i64>, function: Option<&Place>) -> Result<Value, Why> {
    if let Some(row) = function {
        let empty = Map::new();
        let profiles = match cfg.get("function_compilers") {
            Some(p) if truthy(p) => p.as_object().ok_or(Why::Raises)?, // (.get / .values of another type)
            _ => &empty,
        };
        let own = if let Some(offset) = row.rom_offset {
            let key = format!("{offset}:{}", py_opt(row.vram));
            match profiles.get(&key) {
                Some(found) if truthy(found) => Some(found),
                _ => profiles.get(&offset.to_string()),
            }
        } else {
            // (the first in the settings' order: kept here only when there is one candidate, all of them dicts)
            let mut found = None;
            for p in profiles.values() {
                let p = p.as_object().ok_or(Why::Unsure)?;
                let named = matches!(p.get("function"), Some(Value::String(s)) if s == row.name);
                if named && equals_int(p.get("vram"), vram).ok_or(Why::Unsure)? {
                    if found.is_some() {
                        return Err(Why::Unsure);
                    }
                    found = Some(p);
                }
            }
            if let Some(p) = found {
                return with_profile(cfg, p);
            }
            None
        };
        if let Some(own) = own.filter(|o| truthy(o)) {
            let own = own.as_object().ok_or(Why::Raises)?;
            if equals_int(own.get("vram"), vram).ok_or(Why::Unsure)? {
                return with_profile(cfg, own);
            }
        }
    }
    if let Some(ranges) = cfg.get("compiler_ranges").filter(|r| truthy(r)) {
        let ranges = ranges.as_array().ok_or(Why::Unsure)?;
        if let Some(vram) = vram {
            if (vram as f64).abs() > 9007199254740992.0 {
                return Err(Why::Unsure);
            }
            for r in ranges {
                let r = r.as_object().ok_or(Why::Raises)?;
                let start = r.get("start").ok_or(Why::Raises)?;
                let end = r.get("end").ok_or(Why::Raises)?;
                let start = number(start).ok_or(if start.is_number() { Why::Unsure } else { Why::Raises })?;
                if start <= vram as f64 {
                    let end = number(end).ok_or(if end.is_number() { Why::Unsure } else { Why::Raises })?;
                    if (vram as f64) < end {
                        return with_profile(cfg, r);
                    }
                }
            }
        }
    }
    match cfg.get("compiler") {
        Some(default) if default.is_object() => Ok(default.clone()),
        _ => Err(Why::Raises),
    }
}

/// `list(own.get("flags") or [])` / `_flags(flags)` of a profile, as strings, or None for flags of another shape.
fn flag_list(profile: &Value, split: bool) -> Option<Vec<String>> {
    match profile.get("flags") {
        None => Some(vec![]),
        Some(v) if !truthy(v) => Some(vec![]),
        Some(Value::String(s)) if split => Some(py_split(s)),
        Some(Value::Array(a)) => a.iter().map(|f| f.as_str().map(str::to_string)).collect(),
        _ => None,
    }
}

// ------------------------------------------------------------------------------------------------------- the view

/// The summary of `name` in project `slug`, or None for the app to answer.
pub(super) fn summary(db: &Connection, slug: &str, name: &str, trials_db: Opener, levels: &Levels) -> Option<String> {
    let mut statement = db
        .prepare_cached(
            "SELECT f.id,f.project_id,f.status,f.n_insns,f.best_score,f.best_source,f.target,f.size,f.vram,f.rom_offset,\
             p.config FROM functions f JOIN projects p ON p.id=f.project_id WHERE p.slug=? AND f.name=?",
        )
        .ok()?;
    let mut found = statement.query([slug, name]).ok()?;
    let row = found.next().ok()??;
    let id: i64 = row.get(0).ok()?;
    let project: i64 = row.get(1).ok()?;
    let status: String = row.get(2).ok()?;
    let insns = match row.get_ref(3).ok()? {
        ValueRef::Integer(i) => i.to_string(),
        ValueRef::Null => "None".into(),
        _ => return None,
    };
    let best: Option<i64> = match row.get_ref(4).ok()? {
        ValueRef::Integer(i) => Some(i),
        ValueRef::Null => None,
        _ => return None, // (a float score would print as Python prints it)
    };
    let mut hints = Vec::new();
    if status == "open" {
        let source = stored_text(db, row.get_ref(5).ok()?)?.unwrap_or_default();
        let target: Vec<u8> = match row.get_ref(6).ok()? {
            ValueRef::Blob(b) => b.to_vec(),
            ValueRef::Null => vec![],
            _ => return None,
        };
        let size = match row.get_ref(7).ok()? {
            ValueRef::Integer(i) => i.to_string(),
            ValueRef::Null => "None".into(),
            _ => return None,
        };
        let vram: Option<i64> = row.get(8).ok()?;
        let rom_offset: Option<i64> = row.get(9).ok()?;
        let config: String = row.get(10).ok()?;
        let cfg: Value = serde_json::from_str(&config).ok()?;
        let cfg = cfg.as_object()?;
        let place = Place { name, vram, rom_offset };
        let function = Function { id, project, best, target: &target, size: &size, place: &place };
        if let Some(line) = stub_hint(db, id, &source)? {
            hints.push(line);
        }
        if let Some(line) = profile_hint(db, cfg, &function, trials_db)? {
            hints.push(line);
        }
        if let Some(line) = neighbour_level(db, cfg, &function, levels)? {
            hints.push(line);
        }
    }
    drop(found);
    let score = best.map_or("unavailable".to_string(), |s| s.to_string());
    let hints: String = hints.iter().map(|h| format!("{h}\n")).collect();
    Some(format!(
        "{name}: {status}; {insns} instructions; saved historical score {score}.\n{hints}Use section=brief for a \
         working packet, candidate for complete editable C, history/quality/notes for evidence, or get_assembly for \
         instruction pages. Supporting sections accept character offsets start/limit."
    ))
}

struct Function<'a> {
    id: i64,
    project: i64,
    best: Option<i64>,
    target: &'a [u8],
    size: &'a str,
    place: &'a Place<'a>,
}

/// stub_candidates.hint: Some(None) without a line, None when the app has to say.
fn stub_hint(db: &Connection, id: i64, source: &str) -> Option<Option<String>> {
    if source.is_empty() {
        return Some(None);
    }
    let saved: Option<rusqlite::types::Value> = db
        .query_row("SELECT value FROM settings WHERE key=?", [format!("stub-candidate:{id}")], |r| r.get(0))
        .optional()
        .ok()?;
    let Some(saved) = saved else { return Some(None) };
    let rusqlite::types::Value::Text(saved) = saved else { return None };
    let saved: Value = serde_json::from_str(&saved).ok()?;
    let saved = saved.as_object()?;
    let digest = hex(&Sha256::digest(source.as_bytes()));
    if saved.get("source").and_then(Value::as_str) != Some(digest.as_str()) {
        return Some(None);
    }
    let found = saved.get("found")?.as_array()?;
    let [candidate, target] = found.as_slice() else { return None };
    let (candidate, target) = (candidate.as_i64()?, target.as_i64()?);
    Some(Some(format!(
        "This candidate emits {} of the target's {} instructions: it is a stub, so rebuild the missing control flow \
         (loops, branches, calls) from the target assembly or a fresh redraft before tuning registers, operand order or \
         scheduling. Those changes cannot be judged on a body that is not there.",
        thousands(candidate),
        thousands(target)
    )))
}

#[derive(Clone)]
struct Attempt {
    score: i64,
    toolchain: String,
    flags: Vec<String>,
    source: String,
}

/// profile_attempts.kept: the kept attempt, when it was made for the function as it is now.
fn kept(db: &Connection, function: &Function) -> Option<Option<Attempt>> {
    let exists: Option<i64> = db
        .query_row("SELECT 1 FROM sqlite_master WHERE name='profile_attempts'", [], |r| r.get(0))
        .optional()
        .ok()?;
    if exists.is_none() {
        return Some(None);
    }
    let row = db
        .query_row(
            "SELECT score,toolchain,flags,source,target FROM profile_attempts WHERE function_id=?",
            [function.id],
            |r| {
                Ok((
                    r.get::<_, rusqlite::types::Value>(0)?,
                    r.get::<_, rusqlite::types::Value>(1)?,
                    r.get::<_, rusqlite::types::Value>(2)?,
                    r.get::<_, rusqlite::types::Value>(3)?,
                    r.get::<_, rusqlite::types::Value>(4)?,
                ))
            },
        )
        .optional()
        .ok()?;
    let Some(row) = row else { return Some(None) };
    let mut digest = function.target.to_vec();
    digest.extend_from_slice(format!(":{}", function.size).as_bytes());
    let wanted = &hex(&Sha256::digest(&digest))[..20];
    use rusqlite::types::Value as V;
    match row.4 {
        V::Text(t) if t == wanted => {}
        V::Text(_) | V::Null | V::Integer(_) | V::Real(_) => return Some(None),
        V::Blob(_) => return Some(None),
    }
    let (V::Integer(score), V::Text(toolchain), V::Text(flags), V::Text(source)) = (row.0, row.1, row.2, row.3) else {
        return None;
    };
    Some(Some(Attempt { score, toolchain, flags: py_split(&flags), source }))
}

/// The compiler_trial_evidence rows of a function, newest first, from one database: (id, created_at, record).
fn trial_rows(db: &Connection, project: i64, function: i64, legacy: bool) -> Option<Vec<(String, f64, Option<String>)>> {
    if legacy {
        let exists: Option<i64> = db
            .query_row(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='compiler_trial_evidence'",
                [],
                |r| r.get(0),
            )
            .optional()
            .ok()?;
        if exists.is_none() {
            return Some(vec![]);
        }
    }
    let mut statement = db
        .prepare_cached(
            "SELECT id,created_at,record FROM compiler_trial_evidence WHERE project_id=? AND function_id=? \
             ORDER BY created_at DESC,id DESC",
        )
        .ok()?;
    let mut found = statement.query([project, function]).ok()?;
    let mut out = Vec::new();
    while let Some(row) = found.next().ok()? {
        let ValueRef::Text(id) = row.get_ref(0).ok()? else { return None };
        let created = match row.get_ref(1).ok()? {
            ValueRef::Real(f) => f,
            ValueRef::Integer(i) => i as f64,
            _ => return None,
        };
        out.push((String::from_utf8(id.to_vec()).ok()?, created, stored_text(db, row.get_ref(2).ok()?)?));
    }
    Some(out)
}

/// Whether json.loads refuses a text serde_json refused too: not when it may hold what only Python reads (NaN,
/// Infinity, a lone surrogate's escape, nesting past serde_json's depth).
fn python_refuses(text: &str) -> bool {
    !(text.contains("NaN") || text.contains("Infinity") || text.contains("\\u") || text.matches(['[', '{']).count() >= 100)
}

/// match_brief.trials(...)[:1]: the best attempt under a profile that isn't the function's own, from the kept one and
/// compiler_experiments' records. Some(None) when there is none.
fn first_trial(
    db: &Connection,
    cfg: &Map<String, Value>,
    function: &Function,
    held: &Option<Attempt>,
    trials_db: Opener,
) -> Option<Option<Attempt>> {
    let mut found: Vec<((String, String, Vec<String>), Attempt)> = Vec::new();
    let mut put = |item: Attempt| {
        let key = (item.source.clone(), item.toolchain.clone(), item.flags.clone());
        match found.iter_mut().find(|(k, _)| *k == key) {
            Some(slot) => slot.1 = item,
            None => found.push((key, item)),
        }
    };
    if let Some(held) = held {
        put(held.clone());
    }
    // compiler_trial_storage.rows: the project database's table, then the sidecar's (its rows win), newest first.
    let mut rows = trial_rows(db, function.project, function.id, true)?;
    if let Some(sidecar) = trials_db() {
        let sidecar = sidecar.lock().unwrap();
        for row in trial_rows(&sidecar, function.project, function.id, false)? {
            match rows.iter_mut().find(|r| r.0 == row.0) {
                Some(slot) => *slot = row,
                None => rows.push(row),
            }
        }
    }
    rows.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal).then_with(|| a.0.cmp(&b.0)));
    for (_, _, record) in rows {
        // (oldest first: `reversed` of newest first; what Python skips, skipped, what it would raise on, the app's)
        let Some(record) = record else { continue }; // (json.loads(None): TypeError, skipped)
        // (a text json.loads refuses is skipped there; serde_json refuses a few it reads, which are the app's)
        let record: Value = match serde_json::from_str(&record) {
            Ok(record) => record,
            Err(_) if python_refuses(&record) => continue,
            Err(_) => return None,
        };
        let Some(record) = record.as_object() else { continue }; // (record["result"] of another type: TypeError, skipped)
        let (Some(result), Some(source)) = (record.get("result"), record.get("source")) else { continue };
        let Some(result) = result.as_object() else {
            continue; // (result.get on a list or a string: AttributeError, skipped)
        };
        let score = if result.get("exact").is_some_and(truthy) {
            Some(0)
        } else {
            match result.get("score") {
                None | Some(Value::Null) => None,
                Some(Value::Number(n)) if n.is_i64() => n.as_i64(),
                _ => return None,
            }
        };
        let Some(toolchain) = record.get("compiler") else { continue };
        let flags = match record.get("flags") {
            None => vec![],
            Some(f) if !truthy(f) => vec![],
            Some(Value::String(s)) => py_split(s),
            _ => return None,
        };
        let Value::String(source) = source else { return None };
        let Value::String(toolchain) = toolchain else { return None };
        let Some(score) = score else { continue };
        if source.trim_matches(py_space).is_empty() {
            continue;
        }
        put(Attempt { score, toolchain: toolchain.clone(), flags, source: source.clone() });
    }
    if found.is_empty() {
        return Some(None);
    }
    let own = compiler_for(cfg, function.place.vram, Some(function.place)).ok()?; // (raising: the tool's error)
    let mine_toolchain = own.get("toolchain");
    let mine_flags = flag_list(&own, false)?;
    let mut left: Vec<Attempt> = Vec::new();
    for (_, trial) in found {
        let same_toolchain = match mine_toolchain {
            Some(Value::String(t)) => *t == trial.toolchain,
            None | Some(Value::Null) => false,
            Some(_) => return None,
        };
        if !(same_toolchain && trial.flags == mine_flags) {
            left.push(trial);
        }
    }
    left.sort_by_key(|t| t.score); // (stable, as Python's sorted)
    left.truncate(TRIALS);
    Some(left.into_iter().next())
}

/// profile_attempts.hint: Some(None) without a line, None when the app has to say.
fn profile_hint(db: &Connection, cfg: &Map<String, Value>, function: &Function, trials_db: Opener) -> Option<Option<String>> {
    let held = kept(db, function)?;
    let mut candidates = vec![held.clone()];
    if cfg.get("kind").and_then(Value::as_str) != Some("fork") {
        candidates.push(first_trial(db, cfg, function, &held, trials_db)?);
    }
    let mut best: Option<Attempt> = None;
    for item in candidates.into_iter().flatten() {
        if best.as_ref().is_none_or(|b| item.score < b.score) {
            best = Some(item);
        }
    }
    let Some(best) = best else { return Some(None) };
    if function.best.is_some_and(|saved| best.score >= saved) {
        return Some(None);
    }
    Some(Some(format!(
        "A closer attempt (score {}) is kept under {} {}: get_function(section=\"brief\") shows its C and how to use it.",
        best.score,
        best.toolchain,
        best.flags.join(" ")
    )))
}

static LEVEL: std::sync::OnceLock<regex::Regex> = std::sync::OnceLock::new();

fn level_pattern() -> regex::Regex {
    regex::Regex::new(r"\A-O(?:\d|s|g)?(?:,[ps])?\z").expect("a valid pattern")
}

/// neighbour_levels.level: the level the flags name (the last one), without CodeWarrior's `,p`.
fn level(flags: &[String]) -> Option<String> {
    let pattern = LEVEL.get_or_init(level_pattern);
    flags.iter().rev().find(|f| pattern.is_match(f)).map(|f| f.split(',').next().unwrap_or("").to_string())
}

/// Each compiler's optimisation levels (opt_levels.levels), as the app sends them in the routes.
pub(super) type Levels = std::collections::HashMap<String, Vec<String>>;

/// neighbour_levels.with_level: the flags with `new` in place of their level (added when they name none), CodeWarrior's
/// `,p` kept.
fn with_level(flags: &[String], new: &str) -> Vec<String> {
    let pattern = LEVEL.get_or_init(level_pattern);
    let Some(current) = flags.iter().rev().find(|f| pattern.is_match(f)) else {
        let mut out = flags.to_vec();
        out.push(new.to_string());
        return out;
    };
    let suffix = current.find(',').map_or("", |at| &current[at..]);
    flags.iter().map(|f| if pattern.is_match(f) { format!("{new}{suffix}") } else { f.clone() }).collect()
}

/// Python's repr of a str, for the plain text a signature holds; None for anything it would escape or quote otherwise.
fn py_repr(text: &str) -> Option<String> {
    (text.chars().all(|c| (' '..='~').contains(&c) && c != '\'' && c != '\\')).then(|| format!("'{text}'"))
}

/// neighbour_levels._signature: the reuse_trials record of a draft at the neighbours' level.
fn level_signature(function: &Function, toolchain: &str, flags: &[String]) -> Option<String> {
    let mut digest = function.target.to_vec();
    digest.extend_from_slice(format!(":{}", function.size).as_bytes());
    let target = &hex(&Sha256::digest(&digest))[..20];
    let flags: Vec<String> = flags.iter().map(|f| py_repr(f)).collect::<Option<_>>()?;
    let flags = match flags.len() {
        0 => "()".to_string(),
        1 => format!("({},)", flags[0]),
        _ => format!("({})", flags.join(", ")),
    };
    let text = format!("('{target}', {}, {flags})", py_repr(toolchain)?);
    Some(format!("neighbour-level-v1:{}", hex(&Sha256::digest(text.as_bytes()))))
}

/// neighbour_levels.hint: Some(None) without a line, Some(line), or None when the app has to say.
fn neighbour_level(db: &Connection, cfg: &Map<String, Value>, function: &Function, levels: &Levels) -> Option<Option<String>> {
    let Some(no_line) = neighbour_finding(db, cfg, function)? else { return Some(None) };
    let Finding { toolchain, flags, level, count, of } = no_line;
    let Some(known) = levels.get(&toolchain) else { return None }; // (a compiler the app didn't list: its to say)
    if !known.contains(&level) {
        return Some(None);
    }
    let signature = level_signature(function, &toolchain, &with_level(&flags, &level))?;
    let feedback: Option<rusqlite::types::Value> = db
        .query_row("SELECT feedback FROM reuse_trials WHERE function_id=? AND signature=?",
                   rusqlite::params![function.id, signature], |r| r.get(0))
        .optional()
        .ok()?;
    use rusqlite::types::Value as V;
    let seen = match feedback {
        None => None,
        Some(V::Text(text)) => match serde_json::from_str::<Value>(&text) {
            Ok(Value::Object(seen)) => Some(seen),
            _ => return None, // (json.loads' failure is no record; Python's own JSON or a non-dict: the app's)
        },
        Some(V::Null) => None, // (json.loads(None) raises TypeError: no record)
        Some(_) => return None,
    };
    let scored = match seen {
        Some(seen) if !seen.is_empty() => match seen.get("score")? {
            Value::Number(n) if n.is_i64() => format!("a draft there scores {n}"),
            Value::Null => "a draft there scores None".to_string(),
            Value::String(s) => format!("a draft there scores {s}"),
            _ => return None,
        },
        _ => "no draft judged there yet".to_string(),
    };
    Some(Some(format!(
        "{count} of its {of} nearest matched neighbours use {level}, not its own level ({scored}): \
         get_function(section=\"brief\") says how to try it."
    )))
}

/// What neighbour_levels.decide finds before it checks the family's levels.
struct Finding {
    toolchain: String,
    flags: Vec<String>,
    level: String,
    count: i64,
    of: i64,
}

/// neighbour_levels.finding up to the family's levels: Some(None) when it surely gives no line, Some(finding) when a
/// clear majority of the nearest matched neighbours use another level, None when unsure.
fn neighbour_finding(db: &Connection, cfg: &Map<String, Value>, function: &Function) -> Option<Option<Finding>> {
    // profile_detection.supported: a local ROM project (a room's projects are busy: the app answers them)
    if cfg.get("kind").and_then(Value::as_str) != Some("rom") {
        return Some(None);
    }
    // (neighbour_levels._seen gives no line for anything that raises: a project without a default compiler, say)
    let profile = |vram, place: Option<&Place>| match compiler_for(cfg, vram, place) {
        Ok(found) => Ok(found),
        Err(Why::Raises) => Err(Some(None)),
        Err(Why::Unsure) => Err(None),
    };
    let own = match profile(function.place.vram, Some(function.place)) {
        Ok(own) => own,
        Err(answer) => return answer,
    };
    if !own.get("toolchain").is_some_and(truthy) || own.get("cmd").is_some_and(truthy) {
        return Some(None);
    }
    let own_toolchain = own.get("toolchain")?;
    if !own_toolchain.is_string() {
        return Some(None); // (opt_levels.levels of a toolchain that isn't a name raises)
    }
    let mine = level(&flag_list(&own, true)?);
    // nearest: by ROM offset, else address
    let (column, at) = match (function.place.rom_offset, function.place.vram) {
        (Some(offset), _) => ("rom_offset", offset),
        (None, Some(vram)) => ("vram", vram),
        (None, None) => return Some(None),
    };
    let mut near: Vec<(i64, String, Option<i64>, Option<i64>)> = Vec::new();
    for (side, order) in [("<", "DESC"), (">", "ASC")] {
        let sql = format!(
            "SELECT name,vram,rom_offset,{column} FROM functions WHERE project_id=? AND status='matched' \
             AND {column}{side}? ORDER BY {column} {order} LIMIT ?"
        );
        let mut statement = db.prepare_cached(&sql).ok()?;
        let mut found = statement.query(rusqlite::params![function.project, at, NEAREST]).ok()?;
        while let Some(row) = found.next().ok()? {
            let ValueRef::Text(name) = row.get_ref(0).ok()? else { return None };
            let place: i64 = row.get(3).ok()?;
            near.push((
                place.checked_sub(at)?.checked_abs()?,
                String::from_utf8(name.to_vec()).ok()?,
                row.get(1).ok()?,
                row.get(2).ok()?,
            ));
        }
    }
    near.sort_by_key(|n| n.0); // (stable)
    near.truncate(NEAREST as usize);
    let default = cfg.get("compiler").filter(|c| !c.is_null());
    let mut counts: Vec<(String, i64)> = Vec::new();
    let mut of = 0i64;
    for (_, name, vram, rom_offset) in &near {
        let theirs = match profile(*vram, Some(&Place { name, vram: *vram, rom_offset: *rom_offset })) {
            Ok(theirs) => theirs,
            Err(answer) => return answer,
        };
        let neutral = match default {
            None => false,
            Some(default) if !py_eq(&theirs, default)? => false,
            Some(default) => match profile(*vram, None) {
                Ok(plain) => py_eq(default, &plain)?,
                Err(answer) => return answer,
            },
        };
        if theirs.get("cmd").is_some_and(truthy) || !py_eq(theirs.get("toolchain").unwrap_or(&Value::Null), own_toolchain)? || neutral {
            continue;
        }
        of += 1;
        if let Some(found) = level(&flag_list(&theirs, true)?) {
            match counts.iter_mut().find(|(l, _)| *l == found) {
                Some(slot) => slot.1 += 1,
                None => counts.push((found, 1)),
            }
        }
    }
    let Some((best, count)) = counts.iter().max_by(|a, b| (a.1, &a.0).cmp(&(b.1, &b.0))) else {
        return Some(None);
    };
    if Some(best) == mine.as_ref() || *count < MIN_AGREE || (*count as f64) < MAJORITY * of as f64 {
        return Some(None);
    }
    Some(Some(Finding { toolchain: own_toolchain.as_str()?.to_string(), flags: flag_list(&own, true)?, level: best.clone(),
                        count: *count, of }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_neighbour_level_signature_and_flags_are_pythons() {
        // (neighbour_levels._signature and with_level, printed by Python for the same function and flags)
        let place = Place { name: "f", vram: None, rom_offset: None };
        let function = Function { id: 1, project: 1, best: None, target: &[1, 2], size: "8", place: &place };
        let flags = |list: &[&str]| list.iter().map(|f| f.to_string()).collect::<Vec<_>>();
        for (list, digest) in [
            (flags(&[]), "d629a3594ea4d749b5a37ebd08c067bac302d29c94015a92fc59e88bf9507107"),
            (flags(&["-O1"]), "68da7210555b1548585ef21b962f9dc01750f97f0ee3588424258eb952adb978"),
            (flags(&["-G0", "-O4,p"]), "26404857d2eef0405f2c01a5f0fa2b2be69e578067425d0aac20521aeece0cf4"),
        ] {
            assert_eq!(level_signature(&function, "mwcc-2.4", &list), Some(format!("neighbour-level-v1:{digest}")));
        }
        assert_eq!(level_signature(&function, "it's", &[]), None); // (a repr in double quotes: the app's)
        assert_eq!(with_level(&flags(&["-G0", "-O4,p"]), "-O2"), flags(&["-G0", "-O2,p"]));
        assert_eq!(with_level(&flags(&["-G0"]), "-O2"), flags(&["-G0", "-O2"]));
    }

    #[test]
    fn python_formatting() {
        assert_eq!(thousands(0), "0");
        assert_eq!(thousands(999), "999");
        assert_eq!(thousands(1000), "1,000");
        assert_eq!(thousands(-1234567), "-1,234,567");
        assert_eq!(py_split(" -O2\u{1f}-g  -G0 "), vec!["-O2", "-g", "-G0"]);
        assert_eq!(level(&["-O2".into(), "-O4,p".into(), "-g".into()]), Some("-O4".into()));
        assert_eq!(level(&["-G0".into()]), None);
        assert!(python_refuses("not json") && python_refuses("{\"a\": }"));
        assert!(!python_refuses("{\"score\": NaN}") && !python_refuses("\"\\ud800\""));
    }

    #[test]
    fn compiler_for_as_python() {
        let cfg: Value = serde_json::from_str(
            r#"{"compiler": {"toolchain": "gcc", "flags": ["-O2"]},
                "compiler_ranges": [{"start": 100, "end": 200, "toolchain": "gcc", "flags": ["-O1"]}],
                "function_compilers": {"16:150": {"vram": 150, "toolchain": "ido", "flags": ["-O2"]},
                                       "x": {"function": "f", "vram": 300, "toolchain": "ido", "flags": ["-g"]}}}"#,
        )
        .unwrap();
        let cfg = cfg.as_object().unwrap();
        let at = |name, vram, rom_offset| compiler_for(cfg, vram, Some(&Place { name, vram, rom_offset })).unwrap();
        assert_eq!(at("a", Some(150), Some(16))["toolchain"], "ido");
        assert_eq!(at("a", Some(150), Some(17))["flags"][0], "-O1");
        assert_eq!(at("f", Some(300), None)["flags"][0], "-g");
        assert_eq!(at("f", Some(301), None)["flags"][0], "-O2");
        assert_eq!(at("a", None, None)["flags"][0], "-O2");
    }
}
