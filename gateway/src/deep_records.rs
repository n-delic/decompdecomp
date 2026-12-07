//! The records a natively judged candidate leaves behind, written by the Rust `deep-permute` process itself.
//!
//! `app/deep_records.py` writes these through the app's judge process (one `records` request per batch): what `Search._score` leaves
//! for a candidate that was only a trial. This is the same thing without Python: the trial counted under its repair family in
//! `repair_input_effects` (`experiment_evidence.record`: attempted, no edit, same output, worse, failed, improved, the changed
//! spans, the time) and, for a miss that compiled, the candidate's measured output in the function's saved output history
//! (`search_evidence._remember_fingerprint`: the `agent-output-history:<id>` setting). The two are written in ONE transaction of the
//! project's own database (WAL, a busy timeout, `BEGIN IMMEDIATE`), through the same SQL the app uses, so the app, the Python judge
//! and many of these processes can write the same function's rows: the counters are additive upserts, and the history is read,
//! changed and written inside the one transaction.
//!
//! Parity with Python is what the differential test checks (tests/test_deep_records_native.py): the same rows from the same items.
//! What makes that exact: `edits` is `difflib.SequenceMatcher(None, a, b)` over `splitlines(True)` (this file ports it, including
//! `autojunk` for 200 lines or more and the match extension it makes necessary), offsets are counted in characters like Python's
//! `len`, `json.dumps` is written with its separators and `ensure_ascii`, and `round` is Python's (half to even).
//!
//! The scope the rows are filed under (`experiment_evidence.build_scope`: the target and the compiler's identity) is Python's to
//! compute, once, and comes in as `--records-scope`; a project whose compiler settings change during a run keeps filing under the
//! old scope until the next run (the app's own writer would pick the new one up per batch).

use std::collections::HashMap;
use std::path::Path;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

/// `search_evidence.HISTORY`: source variants kept per function in the saved output history.
pub const HISTORY: usize = 24;
/// An item with no baseline: any score beats it (`deep_records.write`'s default).
const NO_BASELINE: i64 = 1_000_000_000;
const BUSY: Duration = Duration::from_secs(60);

const SCHEMA: &str = "CREATE TABLE IF NOT EXISTS repair_input_effects(
 function_id INTEGER NOT NULL REFERENCES functions(id) ON DELETE CASCADE, scope TEXT NOT NULL,
 family TEXT NOT NULL, attempted INTEGER NOT NULL, no_edit INTEGER NOT NULL, same_output INTEGER NOT NULL,
 worse INTEGER NOT NULL, failed INTEGER NOT NULL, improved INTEGER NOT NULL, elapsed_ms INTEGER NOT NULL,
 last_edits TEXT NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY(function_id,scope,family))";

/// `experiment_evidence.EFFECT_COUNT`, character for character in what it does.
const EFFECT_COUNT: &str = "INSERT INTO repair_input_effects VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(function_id,scope,family) DO UPDATE SET attempted=attempted+excluded.attempted,
        no_edit=no_edit+excluded.no_edit,same_output=same_output+excluded.same_output,
        worse=worse+excluded.worse,failed=failed+excluded.failed,improved=improved+excluded.improved,
        elapsed_ms=elapsed_ms+excluded.elapsed_ms,
        last_edits=CASE WHEN excluded.updated_at>=updated_at THEN excluded.last_edits ELSE last_edits END,
        updated_at=MAX(updated_at,excluded.updated_at)";

fn sha(text: &str) -> String {
    Sha256::digest(text.as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect()
}

// ---- Python's str.splitlines(True) ------------------------------------------------------------------------------------------

/// `str.splitlines(True)`: split after `\n`, `\r`, `\r\n`, `\v`, `\f`, `\x1c`-`\x1e`, `\x85`, ` ` and ` `, keeping them.
pub fn splitlines(text: &str) -> Vec<&str> {
    let mut lines = vec![];
    let mut start = 0;
    let mut chars = text.char_indices().peekable();
    while let Some((at, c)) = chars.next() {
        let breaks = matches!(c, '\n' | '\r' | '\u{0b}' | '\u{0c}' | '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}');
        if !breaks {
            continue;
        }
        let mut end = at + c.len_utf8();
        if c == '\r' && matches!(chars.peek(), Some((_, '\n'))) {
            chars.next();
            end += 1;
        }
        lines.push(&text[start..end]);
        start = end;
    }
    if start < text.len() {
        lines.push(&text[start..]);
    }
    lines
}

// ---- difflib.SequenceMatcher(None, a, b) -------------------------------------------------------------------------------------

type Op = (&'static str, usize, usize, usize, usize);

/// Python's `SequenceMatcher(None, a, b)` with its default `autojunk=True`: `get_opcodes`, with `find_longest_match`'s tie-breaking.
/// (No junk function, so only the "popular elements" of a `b` of 200 lines or more are left out of the index, and the matches
/// are then extended through them by the two loops `find_longest_match` runs for elements that are not junk.)
struct Matcher<'a> {
    a: &'a [&'a str],
    b: &'a [&'a str],
    b2j: HashMap<&'a str, Vec<usize>>,
}

impl<'a> Matcher<'a> {
    fn new(a: &'a [&'a str], b: &'a [&'a str]) -> Self {
        let mut b2j: HashMap<&str, Vec<usize>> = HashMap::new();
        for (index, line) in b.iter().enumerate() {
            b2j.entry(line).or_default().push(index);
        }
        if b.len() >= 200 {
            let test = b.len() / 100 + 1;
            let popular: Vec<&str> = b2j.iter().filter(|(_, indexes)| indexes.len() > test).map(|(line, _)| *line).collect();
            for line in popular {
                b2j.remove(line);
            }
        }
        Matcher { a, b, b2j }
    }

    fn longest(&self, alo: usize, ahi: usize, blo: usize, bhi: usize, j2len: &mut HashMap<usize, usize>, newj2len: &mut HashMap<usize, usize>) -> (usize, usize, usize) {
        let (mut besti, mut bestj, mut bestsize) = (alo, blo, 0usize);
        j2len.clear();
        for i in alo..ahi {
            newj2len.clear();
            if let Some(js) = self.b2j.get(self.a[i]) {
                for &j in js {
                    if j < blo {
                        continue;
                    }
                    if j >= bhi {
                        break;
                    }
                    let k = if j > 0 { j2len.get(&(j - 1)).copied().unwrap_or(0) } else { 0 } + 1;
                    newj2len.insert(j, k);
                    if k > bestsize {
                        besti = i + 1 - k;
                        bestj = j + 1 - k;
                        bestsize = k;
                    }
                }
            }
            std::mem::swap(j2len, newj2len);
        }
        while besti > alo && bestj > blo && self.a[besti - 1] == self.b[bestj - 1] {
            besti -= 1;
            bestj -= 1;
            bestsize += 1;
        }
        while besti + bestsize < ahi && bestj + bestsize < bhi && self.a[besti + bestsize] == self.b[bestj + bestsize] {
            bestsize += 1;
        }
        (besti, bestj, bestsize)
    }

    fn matching_blocks(&self) -> Vec<(usize, usize, usize)> {
        let (la, lb) = (self.a.len(), self.b.len());
        let mut queue = vec![(0, la, 0, lb)];
        let mut blocks: Vec<(usize, usize, usize)> = vec![];
        let mut j2len = HashMap::new();
        let mut newj2len = HashMap::new();
        while let Some((alo, ahi, blo, bhi)) = queue.pop() {
            let (i, j, k) = self.longest(alo, ahi, blo, bhi, &mut j2len, &mut newj2len);
            if k > 0 {
                blocks.push((i, j, k));
                if alo < i && blo < j {
                    queue.push((alo, i, blo, j));
                }
                if i + k < ahi && j + k < bhi {
                    queue.push((i + k, ahi, j + k, bhi));
                }
            }
        }
        blocks.sort();
        let mut out = vec![];
        let (mut i1, mut j1, mut k1) = (0usize, 0usize, 0usize);
        for (n, &(i2, j2, k2)) in blocks.iter().enumerate() {
            if n == 0 {
                i1 = i2;
                j1 = j2;
                k1 = k2;
                continue;
            }
            if i1 + k1 == i2 && j1 + k1 == j2 {
                k1 += k2;
            } else {
                if k1 > 0 {
                    out.push((i1, j1, k1));
                }
                i1 = i2;
                j1 = j2;
                k1 = k2;
            }
        }
        if k1 > 0 {
            out.push((i1, j1, k1));
        }
        out.push((la, lb, 0));
        out
    }

    fn opcodes(&self) -> Vec<Op> {
        let (mut i, mut j) = (0usize, 0usize);
        let mut out = vec![];
        for (ai, bj, size) in self.matching_blocks() {
            let tag = if i < ai && j < bj {
                "replace"
            } else if i < ai {
                "delete"
            } else if j < bj {
                "insert"
            } else {
                ""
            };
            if !tag.is_empty() {
                out.push((tag, i, ai, j, bj));
            }
            i = ai + size;
            j = bj + size;
            if size > 0 {
                out.push(("equal", ai, i, bj, j));
            }
        }
        out
    }
}

fn line_offsets(lines: &[&str]) -> Vec<usize> {
    let mut at = 0;
    let mut out = Vec::with_capacity(lines.len() + 1);
    out.push(0);
    for line in lines {
        at += line.chars().count();
        out.push(at);
    }
    out
}

fn edits_with_left(left: &[&str], left_at: &[usize], after: &str) -> Vec<(usize, usize, usize, usize)> {
    let right = splitlines(after);
    let right_at = line_offsets(&right);
    Matcher::new(left, &right)
        .opcodes()
        .into_iter()
        .filter(|(tag, ..)| *tag != "equal")
        .map(|(_, a, b, c, d)| (left_at[a], left_at[b], right_at[c], right_at[d]))
        .take(8)
        .collect()
}

/// `experiment_evidence.edits`: the changed spans of `after` against `before` as `(before_start, before_end, after_start, after_end)`
/// character offsets, at most eight.
pub fn edits(before: &str, after: &str) -> Vec<(usize, usize, usize, usize)> {
    let left = splitlines(before);
    let left_at = line_offsets(&left);
    edits_with_left(&left, &left_at, after)
}

/// `json.dumps(edits(..))`: `[{"before_start": 0, "before_end": 12, "after_start": 0, "after_end": 15}]`.
pub fn edits_json(changes: &[(usize, usize, usize, usize)]) -> String {
    let spans: Vec<String> = changes
        .iter()
        .map(|(a, b, c, d)| format!("{{\"before_start\": {a}, \"before_end\": {b}, \"after_start\": {c}, \"after_end\": {d}}}"))
        .collect();
    format!("[{}]", spans.join(", "))
}

// ---- json.dumps for the history row ------------------------------------------------------------------------------------------

/// A string as Python's `json.dumps` writes it (`ensure_ascii`): `\uXXXX` for everything outside ASCII, in surrogate pairs above U+FFFF.
pub fn py_string(text: &str) -> String {
    let mut out = String::from("\"");
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 || (c as u32) > 0x7e => {
                let mut units = [0u16; 2];
                for unit in c.encode_utf16(&mut units) {
                    out.push_str(&format!("\\u{unit:04x}"));
                }
            }
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

/// What the history setting holds: `{"scope": ..., "history": [[digest, output, family], ...]}` as `json.dumps` writes it.
fn history_json(scope: &str, history: &[[String; 3]]) -> String {
    let entries: Vec<String> = history.iter().map(|entry| format!("[{}, {}, {}]", py_string(&entry[0]), py_string(&entry[1]), py_string(&entry[2]))).collect();
    format!("{{\"scope\": {}, \"history\": [{}]}}", py_string(scope), entries.join(", "))
}

// ---- the batch -----------------------------------------------------------------------------------------------------------------

/// The counters of one (key, family): `trial_bookkeeping.sums(old, new, 3, newest=11)` as a batch merges them.
struct Effect {
    counts: [i64; 7],
    last_edits: String,
    updated_at: f64,
}

fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|elapsed| elapsed.as_secs_f64()).unwrap_or(0.0)
}

/// Python's `round(x)` (half to even), as the `max(0, round(elapsed_ms))` of `experiment_evidence.record` uses it.
fn round_ms(elapsed: f64) -> i64 {
    (elapsed.round_ties_even() as i64).max(0)
}

/// The app's cross-process writer admission (`writer_gate.py`): an exclusive `flock` on `<database>.writer.lock`, taken before a write
/// transaction so a Python writer that waits for the file lock (and runs with no SQLite busy timeout for a moment) never meets this
/// process's transaction. Released when dropped. Off Unix there is no `flock`: SQLite's own lock and the busy timeout stand alone.
pub struct Gate(#[cfg(unix)] std::fs::File);

#[cfg(unix)]
mod unix_lock {
    extern "C" {
        pub fn flock(fd: i32, operation: i32) -> i32;
    }
    pub const LOCK_EX: i32 = 2;
    pub const LOCK_NB: i32 = 4;
    pub const LOCK_UN: i32 = 8;
}

impl Gate {
    pub fn hold(db_path: &Path) -> Result<Gate, String> {
        Gate::hold_within(db_path, BUSY)
    }

    /// `hold`, giving up after `limit` (a write that must never wait long, writes.rs: it declines instead).
    pub fn hold_within(db_path: &Path, limit: Duration) -> Result<Gate, String> {
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            use std::os::unix::io::AsRawFd;
            let resolved = db_path.canonicalize().map_err(|error| format!("cannot resolve {}: {error}", db_path.display()))?;
            let mut name = resolved.into_os_string();
            name.push(".writer.lock");
            let file = std::fs::OpenOptions::new().read(true).write(true).create(true).mode(0o600).open(&name).map_err(|error| format!("cannot open the writer lock: {error}"))?;
            let started = std::time::Instant::now();
            loop {
                if unsafe { unix_lock::flock(file.as_raw_fd(), unix_lock::LOCK_EX | unix_lock::LOCK_NB) } == 0 {
                    return Ok(Gate(file));
                }
                if started.elapsed() > limit {
                    return Err(format!("another process kept the project's writer lock for {} s", limit.as_secs()));
                }
                std::thread::sleep(Duration::from_millis(2));
            }
        }
        #[cfg(not(unix))]
        {
            let _ = (db_path, limit);
            Ok(Gate())
        }
    }
}

#[cfg(unix)]
impl Drop for Gate {
    fn drop(&mut self) {
        use std::os::unix::io::AsRawFd;
        unsafe { unix_lock::flock(self.0.as_raw_fd(), unix_lock::LOCK_UN) };
    }
}

pub fn open(db_path: &Path) -> Result<Connection, String> {
    // with the app's SQL functions: the triggers on the tables written here call them (sql_functions.rs)
    let connection = crate::sql_functions::open(db_path)?;
    connection.busy_timeout(BUSY).map_err(|error| error.to_string())?;
    Ok(connection)
}

/// `large_text_storage.MIN_BYTES`: texts of at least this many UTF-8 bytes are stored in `text_payloads`.
pub const LARGE_TEXT_MIN_BYTES: usize = 512;

/// One non-matching improvement (`0 < score < best_score`) to commit directly in the project's database.
pub struct Improvement<'a> {
    pub function_id: i64,
    pub agent_id: Option<i64>,
    pub score: i64,
    pub source: &'a str,
    pub context_version: Option<i64>,
    /// Optional trial record `(scope, item, bases)` to commit in the same transaction (`repair_input_effects` + output history).
    pub trial: Option<(&'a str, &'a Value, &'a Map<String, Value>)>,
}

/// What `commit_improvement` did in the project database.
#[derive(Debug, PartialEq, Eq)]
pub enum CommitOutcome {
    /// Committed the attempt and updated `functions.best_score` / `best_source`.
    Improved { attempt_id: i64, score_before: Option<i64> },
    /// Another writer already beat or tied this score: attempt was recorded, `functions.best_*` was NOT overwritten.
    Stale { attempt_id: i64, current_best: Option<i64> },
    /// Function is no longer `open` (e.g. concurrently matched): nothing was written.
    NotOpen { status: String },
    /// Candidate is in `candidate-quality:<id>` pending review: nothing was written (caller should delegate to Python).
    Reported,
}

fn sha_bytes(text: &str) -> Vec<u8> {
    Sha256::digest(text.as_bytes()).to_vec()
}

fn pack_payload(text: &str) -> Result<Vec<u8>, String> {
    use flate2::write::ZlibEncoder;
    use flate2::Compression;
    use std::io::Write;
    let bytes = text.as_bytes();
    let level = if bytes.len() > 1024 * 1024 { Compression::new(1) } else { Compression::default() };
    let mut encoder = ZlibEncoder::new(Vec::new(), level);
    encoder.write_all(bytes).map_err(|error| error.to_string())?;
    encoder.finish().map_err(|error| error.to_string())
}

fn has_sqlite_object(tx: &rusqlite::Transaction, kind: &str, name: &str) -> Result<bool, String> {
    tx.query_row("SELECT 1 FROM sqlite_master WHERE type=?1 AND name=?2", params![kind, name], |_| Ok(true))
        .optional()
        .map_err(|error| error.to_string())
        .map(|found| found.unwrap_or(false))
}

fn has_column(tx: &rusqlite::Transaction, table: &str, column: &str) -> Result<bool, String> {
    let mut stmt = tx.prepare(&format!("PRAGMA table_info({table})")).map_err(|error| error.to_string())?;
    let mut rows = stmt.query([]).map_err(|error| error.to_string())?;
    while let Some(row) = rows.next().map_err(|error| error.to_string())? {
        if row.get::<_, String>(1).map_err(|error| error.to_string())? == column {
            return Ok(true);
        }
    }
    Ok(false)
}

fn is_reported_source(tx: &rusqlite::Transaction, function_id: i64, source_digest: &str) -> Result<bool, String> {
    if !has_sqlite_object(tx, "table", "settings")? {
        return Ok(false);
    }
    let key = format!("candidate-quality:{function_id}");
    let saved: Option<String> = tx
        .query_row("SELECT value FROM settings WHERE key=?1", params![key], |row| row.get(0))
        .optional()
        .map_err(|error| error.to_string())?;
    let Some(value) = saved.and_then(|text| serde_json::from_str::<Value>(&text).ok()) else { return Ok(false) };
    Ok(value.as_array().into_iter().flatten().any(|report| {
        report["source_hash"].as_str() == Some(source_digest)
            && report.get("review").and_then(Value::as_str).unwrap_or("pending") == "pending"
    }))
}

fn store_text_payload(tx: &rusqlite::Transaction, text: &str, digest_hex: &str) -> Result<(), String> {
    let packed = pack_payload(text)?;
    tx.execute(
        "INSERT OR IGNORE INTO text_payloads(hash, payload, raw_bytes) VALUES(?1, ?2, ?3)",
        params![digest_hex, packed, text.len() as i64],
    )
    .map_err(|error| error.to_string())?;
    Ok(())
}

/// Commit a non-matching improvement (`0 < score < best_score`) directly in the project's SQLite database behind `writer_gate.py`'s
/// `flock` (`BEGIN IMMEDIATE`), matching `Network._record(..., matched=False, via="permuter")` for a non-room ROM-mode function.
///
/// Never overwrites a better/equal `best_score` or a non-`open` (e.g. concurrently matched) function. When the app's packing triggers
/// (`pack_attempts_insert`, `large_functions_best_source_update`) are present they populate `text_payloads`, `payload_links`,
/// `history_revisions` and `progress_dirty` automatically; when absent on a minimal schema with `text_payloads`, this function packs
/// texts of >= 512 bytes directly using the same SHA-256 + zlib format.
pub fn commit_improvement(connection: &mut Connection, imp: &Improvement<'_>) -> Result<CommitOutcome, String> {
    if imp.score <= 0 {
        return Err("commit_improvement is only for non-matching improvements (score > 0)".into());
    }
    let _gate = match connection.path() {
        Some(path) if !path.is_empty() => Some(Gate::hold(Path::new(path))?),
        _ => None,
    };
    let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate).map_err(|error| error.to_string())?;
    let (_project_id, status, score_before, n_insns): (i64, String, Option<i64>, Option<i64>) = transaction
        .query_row("SELECT project_id, status, best_score, n_insns FROM functions WHERE id=?1", params![imp.function_id], |row| {
            Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?))
        })
        .optional()
        .map_err(|error| error.to_string())?
        .ok_or_else(|| format!("function {} was not found", imp.function_id))?;
    if status != "open" {
        return Ok(CommitOutcome::NotOpen { status });
    }
    let source_digest = sha(imp.source);
    if is_reported_source(&transaction, imp.function_id, &source_digest)? {
        return Ok(CommitOutcome::Reported);
    }
    let context_version = imp.context_version.unwrap_or(0);
    // Record trial evidence BEFORE updating `functions.best_source` so a fallback base lookup still reads the prior best.
    if let Some((scope, item, bases)) = imp.trial {
        write_in_tx(&transaction, imp.function_id, scope, std::slice::from_ref(item), bases)?;
    }
    let timestamp = now();
    let has_text_payloads = has_sqlite_object(&transaction, "table", "text_payloads")?;
    let has_fn_trigger = has_sqlite_object(&transaction, "trigger", "large_functions_best_source_update")?;
    let has_attempt_trigger = has_sqlite_object(&transaction, "trigger", "pack_attempts_insert")?;

    transaction
        .execute("UPDATE functions SET attempts=attempts+1, last_checked=?1 WHERE id=?2", params![timestamp, imp.function_id])
        .map_err(|error| error.to_string())?;

    let under_ceiling = i64::from(imp.score < n_insns.unwrap_or(0) * 100);
    let improved = if !has_fn_trigger && has_text_payloads && imp.source.len() >= LARGE_TEXT_MIN_BYTES {
        store_text_payload(&transaction, imp.source, &source_digest)?;
        let digest_blob = sha_bytes(imp.source);
        transaction
            .execute(
                "UPDATE functions SET best_score=?1, best_source=?2, best_agent_id=?3, \
                 last_improved=CASE WHEN ?4 THEN ?5 ELSE last_improved END \
                 WHERE id=?6 AND status='open' AND (best_source IS NULL OR best_score IS NULL OR best_score > ?7)",
                params![imp.score, digest_blob, imp.agent_id, under_ceiling, timestamp, imp.function_id, imp.score],
            )
            .map_err(|error| error.to_string())?
            > 0
    } else {
        transaction
            .execute(
                "UPDATE functions SET best_score=?1, best_source=?2, best_agent_id=?3, \
                 last_improved=CASE WHEN ?4 THEN ?5 ELSE last_improved END \
                 WHERE id=?6 AND status='open' AND (best_source IS NULL OR best_score IS NULL OR best_score > ?7)",
                params![imp.score, imp.source, imp.agent_id, under_ceiling, timestamp, imp.function_id, imp.score],
            )
            .map_err(|error| error.to_string())?
            > 0
    };

    let improved_flag = i64::from(improved);
    if !has_attempt_trigger && has_text_payloads && has_column(&transaction, "attempts", "source_hash")? {
        store_text_payload(&transaction, imp.source, &source_digest)?;
        if has_column(&transaction, "attempts", "source_digest")? {
            transaction
                .execute(
                    "INSERT INTO attempts(function_id,agent_id,score,compiled,context_version,source,source_hash,source_digest,\
                     created_at,via,handoff_inputs,diff_digest,score_before,score_improved,steering) \
                     VALUES(?1,?2,?3,1,?4,NULL,?5,?6,?7,'permuter',NULL,NULL,?8,?9,NULL)",
                    params![imp.function_id, imp.agent_id, imp.score, context_version, source_digest, source_digest, timestamp, score_before, improved_flag],
                )
                .map_err(|error| error.to_string())?;
        } else {
            transaction
                .execute(
                    "INSERT INTO attempts(function_id,agent_id,score,compiled,context_version,source,source_hash,\
                     created_at,via,handoff_inputs,diff_digest,score_before,score_improved,steering) \
                     VALUES(?1,?2,?3,1,?4,NULL,?5,?6,'permuter',NULL,NULL,?7,?8,NULL)",
                    params![imp.function_id, imp.agent_id, imp.score, context_version, source_digest, timestamp, score_before, improved_flag],
                )
                .map_err(|error| error.to_string())?;
        }
    } else {
        transaction
            .execute(
                "INSERT INTO attempts(function_id,agent_id,score,compiled,context_version,source,\
                 created_at,via,handoff_inputs,diff_digest,score_before,score_improved,steering) \
                 VALUES(?1,?2,?3,1,?4,?5,?6,'permuter',NULL,NULL,?7,?8,NULL)",
                params![imp.function_id, imp.agent_id, imp.score, context_version, imp.source, timestamp, score_before, improved_flag],
            )
            .map_err(|error| error.to_string())?;
    }
    let attempt_id = transaction.last_insert_rowid();
    transaction.commit().map_err(|error| error.to_string())?;
    if improved {
        Ok(CommitOutcome::Improved { attempt_id, score_before })
    } else {
        Ok(CommitOutcome::Stale { attempt_id, current_best: score_before })
    }
}

struct PreparedBatch {
    effects: Vec<((String, String), Effect)>,
    history_updates: Vec<[String; 3]>,
    written: usize,
}

fn prepare_items(scope: &str, items: &[Value], bases: &Map<String, Value>, fallback: Option<(&str, &str)>) -> PreparedBatch {
    let mut base_cache: HashMap<&str, (Vec<&str>, Vec<usize>)> = HashMap::new();
    let mut scope_keys: HashMap<&str, String> = HashMap::new();
    let mut effects: Vec<((String, String), Effect)> = vec![];
    let mut history_updates: Vec<[String; 3]> = vec![];
    let mut written = 0;
    for item in items {
        let family = item["family"].as_str().unwrap_or("");
        let source = item["source"].as_str().unwrap_or("");
        let base_hash = item["base"]
            .as_str()
            .filter(|text| !text.is_empty())
            .unwrap_or_else(|| fallback.map(|(_, h)| h).unwrap_or(""));
        let digest = sha(source);
        if digest == base_hash {
            continue; // the base is measured, not tried
        }
        let before = bases
            .get(base_hash)
            .and_then(Value::as_str)
            .unwrap_or_else(|| fallback.map(|(text, _)| text).unwrap_or(""));
        let score = item["score"].as_i64();
        let baseline = item["baseline"].as_i64().unwrap_or(NO_BASELINE);
        let output = item["output"].as_str().filter(|text| !text.is_empty());
        if score.is_some_and(|score| score > 0) {
            if let Some(output) = output {
                history_updates.push([
                    digest.clone(),
                    output.to_string(),
                    if family.is_empty() { "manual".into() } else { family.to_string() },
                ]);
            }
        }
        if !family.is_empty() {
            let key = scope_keys
                .entry(base_hash)
                .or_insert_with(|| sha(&format!("{scope}{base_hash}")))
                .clone();
            let (left, left_at) = base_cache.entry(before).or_insert_with(|| {
                let lines = splitlines(before);
                let offsets = line_offsets(&lines);
                (lines, offsets)
            });
            let changes = edits_with_left(left, left_at, source);
            let improved = score.is_some_and(|score| score < baseline);
            let same = match (item["prior"].as_str(), item["output"].as_str()) {
                (Some(prior), Some(measured)) => prior == measured,
                _ => false,
            };
            let changed = !changes.is_empty();
            let counts = [
                1,
                i64::from(!changed),
                i64::from(changed && same),
                i64::from(score.is_some_and(|score| score > baseline)),
                i64::from(changed && score.is_none()),
                i64::from(improved),
                round_ms(item["elapsed_ms"].as_f64().unwrap_or(0.0)),
            ];
            let (last_edits, updated_at) = (edits_json(&changes), now());
            match effects.iter_mut().find(|((k, f), _)| *k == key && f == family) {
                Some((_, old)) => {
                    for (total, add) in old.counts.iter_mut().zip(counts) {
                        *total += add;
                    }
                    if updated_at >= old.updated_at {
                        old.last_edits = last_edits;
                    }
                    old.updated_at = old.updated_at.max(updated_at);
                }
                None => effects.push(((key, family.to_string()), Effect { counts, last_edits, updated_at })),
            }
        }
        written += 1;
    }
    PreparedBatch { effects, history_updates, written }
}

fn commit_prepared_in_tx(transaction: &rusqlite::Transaction, function_id: i64, scope: &str, batch: PreparedBatch) -> Result<usize, String> {
    transaction.execute(SCHEMA, []).map_err(|error| error.to_string())?;
    for ((key, family), effect) in &batch.effects {
        let [attempted, no_edit, same_output, worse, failed, improved, elapsed] = effect.counts;
        transaction
            .execute(
                EFFECT_COUNT,
                params![function_id, key, family, attempted, no_edit, same_output, worse, failed, improved, elapsed, effect.last_edits, effect.updated_at],
            )
            .map_err(|error| error.to_string())?;
    }
    if !batch.history_updates.is_empty() {
        let mut list = load_history(transaction, function_id, scope)?;
        for entry in batch.history_updates {
            list.retain(|existing| existing[0] != entry[0]);
            list.push(entry);
            if list.len() > HISTORY {
                list.drain(..list.len() - HISTORY);
            }
        }
        transaction
            .execute("INSERT OR REPLACE INTO settings VALUES(?,?)", params![history_key(function_id), history_json(scope, &list)])
            .map_err(|error| error.to_string())?;
    }
    Ok(batch.written)
}

/// Write `items` ({source, family, base, score, baseline, output, prior, elapsed_ms}) as `deep_records.write` does, and return how
/// many were recorded. `bases`: {sha256: text} of the sources the items were measured against; a base not given is the function's saved
/// best source (read inside the transaction, so a best the app kept meanwhile is the one used).
pub fn write(connection: &mut Connection, function_id: i64, scope: &str, items: &[Value], bases: &Map<String, Value>) -> Result<usize, String> {
    if items.is_empty() {
        return Ok(0);
    }
    // Precompute SequenceMatcher diffs & SHA-256 digests BEFORE acquiring the cross-process flock + SQLite write lock
    // whenever every item's base is already in `bases` (the common case for deep_judge batches).
    let all_bases_known = items.iter().all(|item| {
        item["base"]
            .as_str()
            .filter(|text| !text.is_empty())
            .is_some_and(|key| bases.get(key).and_then(Value::as_str).is_some())
    });
    let prepared = all_bases_known.then(|| prepare_items(scope, items, bases, None));
    let _gate = match connection.path() {
        Some(path) if !path.is_empty() => Some(Gate::hold(Path::new(path))?),
        _ => None,
    };
    let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate).map_err(|error| error.to_string())?;
    let written = match prepared {
        Some(batch) => commit_prepared_in_tx(&transaction, function_id, scope, batch)?,
        None => write_in_tx(&transaction, function_id, scope, items, bases)?,
    };
    transaction.commit().map_err(|error| error.to_string())?;
    Ok(written)
}

fn write_in_tx(transaction: &rusqlite::Transaction, function_id: i64, scope: &str, items: &[Value], bases: &Map<String, Value>) -> Result<usize, String> {
    if items.is_empty() {
        return Ok(0);
    }
    // The saved best, resolved as the app's views resolve it: plain text, or the hash of a payload in `text_payloads`.
    let fallback: String = transaction
        .query_row("SELECT best_source FROM functions WHERE id=?", params![function_id], |row| {
            Ok(crate::native::stored_text(transaction, row.get_ref(0)?).flatten())
        })
        .optional()
        .map_err(|error| error.to_string())?
        .flatten()
        .unwrap_or_default();
    let fallback_hash = sha(&fallback);
    let batch = prepare_items(scope, items, bases, Some((&fallback, &fallback_hash)));
    commit_prepared_in_tx(transaction, function_id, scope, batch)
}

fn history_key(function_id: i64) -> String {
    format!("agent-output-history:{function_id}")
}

/// The saved history when it is filed under `scope`, else empty (`search_evidence._remember_fingerprint`).
fn load_history(connection: &Connection, function_id: i64, scope: &str) -> Result<Vec<[String; 3]>, String> {
    let saved: Option<String> = connection
        .query_row("SELECT value FROM settings WHERE key=?", params![history_key(function_id)], |row| row.get(0))
        .optional()
        .map_err(|error| error.to_string())?;
    let Some(value) = saved.and_then(|text| serde_json::from_str::<Value>(&text).ok()) else { return Ok(vec![]) };
    if value["scope"].as_str() != Some(scope) {
        return Ok(vec![]);
    }
    let mut out = vec![];
    for entry in value["history"].as_array().into_iter().flatten() {
        let parts: Vec<&str> = entry.as_array().into_iter().flatten().filter_map(Value::as_str).collect();
        if let [digest, output, family] = parts[..] {
            out.push([digest.to_string(), output.to_string(), family.to_string()]);
        }
    }
    Ok(out)
}

/// `decomp-mcp-gateway deep-records`: one JSON object on stdin:
/// - `{db, function, scope, items, bases}` -> writes trial records, prints `{"written": n}`
/// - `{"cmd": "commit_improvement", db, function, agent_id?, score, source, context_version?, scope?, item?, bases?}` ->
///   commits a non-matching improvement natively, prints `{"outcome": "improved"|"stale"|"not_open"|"reported", ...}`.
/// The differential tests drive this; the search process calls `write` and `commit_improvement` directly.
pub fn serve() -> i32 {
    let mut text = String::new();
    if std::io::Read::read_to_string(&mut std::io::stdin(), &mut text).is_err() {
        return 2;
    }
    let request: Value = match serde_json::from_str(&text) {
        Ok(value) => value,
        Err(error) => {
            println!("{}", serde_json::json!({"error": format!("not JSON: {error}")}));
            return 2;
        }
    };
    if request["cmd"].as_str() == Some("commit_improvement") {
        let result = (|| -> Result<Value, String> {
            let mut connection = open(Path::new(request["db"].as_str().ok_or("`db` is missing")?))?;
            let function_id = request["function"].as_i64().ok_or("`function` is missing")?;
            let score = request["score"].as_i64().ok_or("`score` is missing")?;
            let source = request["source"].as_str().ok_or("`source` is missing")?;
            let agent_id = request["agent_id"].as_i64();
            let context_version = request["context_version"].as_i64();
            let scope = request["scope"].as_str();
            let item = request.get("item").filter(|v| v.is_object());
            let bases = request["bases"].as_object().cloned().unwrap_or_default();
            let trial = match (scope, item) {
                (Some(s), Some(i)) if !s.is_empty() => Some((s, i, &bases)),
                _ => None,
            };
            let imp = Improvement { function_id, agent_id, score, source, context_version, trial };
            match commit_improvement(&mut connection, &imp)? {
                CommitOutcome::Improved { attempt_id, score_before } => {
                    Ok(serde_json::json!({"outcome": "improved", "attempt_id": attempt_id, "score_before": score_before}))
                }
                CommitOutcome::Stale { attempt_id, current_best } => {
                    Ok(serde_json::json!({"outcome": "stale", "attempt_id": attempt_id, "current_best": current_best}))
                }
                CommitOutcome::NotOpen { status } => Ok(serde_json::json!({"outcome": "not_open", "status": status})),
                CommitOutcome::Reported => Ok(serde_json::json!({"outcome": "reported"})),
            }
        })();
        return match result {
            Ok(reply) => {
                println!("{reply}");
                0
            }
            Err(error) => {
                println!("{}", serde_json::json!({"error": error}));
                1
            }
        };
    }
    let result = (|| {
        let mut connection = open(Path::new(request["db"].as_str().ok_or("`db` is missing")?))?;
        let items = request["items"].as_array().cloned().unwrap_or_default();
        let bases = request["bases"].as_object().cloned().unwrap_or_default();
        write(&mut connection, request["function"].as_i64().ok_or("`function` is missing")?, request["scope"].as_str().ok_or("`scope` is missing")?, &items, &bases)
    })();
    match result {
        Ok(written) => {
            println!("{}", serde_json::json!({"written": written}));
            0
        }
        Err(error) => {
            println!("{}", serde_json::json!({"error": error}));
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splitlines_breaks_where_python_does() {
        assert_eq!(splitlines("a\nb\r\nc\rd"), vec!["a\n", "b\r\n", "c\r", "d"]);
        assert_eq!(splitlines("x\u{0b}y\u{0c}z\u{1c}\u{2028}w"), vec!["x\u{0b}", "y\u{0c}", "z\u{1c}", "\u{2028}", "w"]);
        assert!(splitlines("").is_empty());
        assert_eq!(splitlines("one"), vec!["one"]);
    }

    #[test]
    fn edits_count_characters_not_bytes_and_cap_at_eight() {
        // "é" is one character (two bytes): the offsets are Python's len()
        let spans = edits("é\nb\n", "é\nc\n");
        assert_eq!(spans, vec![(2, 4, 2, 4)]);
        let before: String = (0..40).map(|n| format!("l{n}\n")).collect();
        let after: String = (0..40).map(|n| if n % 2 == 0 { format!("x{n}\n") } else { format!("l{n}\n") }).collect();
        assert_eq!(edits(&before, &after).len(), 8);
        assert!(edits("same\n", "same\n").is_empty());
    }

    #[test]
    fn json_is_written_the_way_python_writes_it() {
        assert_eq!(edits_json(&[(0, 12, 0, 15), (20, 22, 25, 26)]),
                   "[{\"before_start\": 0, \"before_end\": 12, \"after_start\": 0, \"after_end\": 15}, {\"before_start\": 20, \"before_end\": 22, \"after_start\": 25, \"after_end\": 26}]");
        assert_eq!(edits_json(&[]), "[]");
        assert_eq!(py_string("a\"b\\c\né😀"), "\"a\\\"b\\\\c\\n\\u00e9\\ud83d\\ude00\"");
        assert_eq!(history_json("s", &[["d".into(), "o".into(), "f".into()]]), "{\"scope\": \"s\", \"history\": [[\"d\", \"o\", \"f\"]]}");
    }

    #[test]
    fn rounding_is_half_to_even() {
        assert_eq!((round_ms(0.5), round_ms(1.5), round_ms(2.5), round_ms(-3.0)), (0, 2, 2, 0));
    }

    /// A scratch folder that goes away with the test (the crate has no tempfile dependency).
    struct Folder(std::path::PathBuf);
    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn database() -> (Folder, std::path::PathBuf) {
        static COUNT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let folder = Folder(std::env::temp_dir().join(format!("deep-records-{}-{}", std::process::id(), COUNT.fetch_add(1, std::sync::atomic::Ordering::Relaxed))));
        std::fs::create_dir_all(&folder.0).unwrap();
        let path = folder.0.join("project.sqlite3");
        let connection = Connection::open(&path).unwrap();
        connection
            .execute_batch(
                "PRAGMA journal_mode=WAL; CREATE TABLE functions(id INTEGER PRIMARY KEY, best_source TEXT);
                 CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
                 INSERT INTO functions VALUES(7, 'int f(void) {\n    return 1;\n}\n');",
            )
            .unwrap();
        (folder, path)
    }

    fn item(source: &str, family: &str, score: Option<i64>, output: Option<&str>) -> Value {
        serde_json::json!({"source": source, "family": family, "score": score, "baseline": 50, "output": output, "prior": "rs1:base", "elapsed_ms": 12.5})
    }

    #[test]
    fn a_batch_counts_the_trials_and_keeps_the_history_in_one_transaction() {
        let (_folder, path) = database();
        let mut connection = open(&path).unwrap();
        let items = vec![
            item("int f(void) {\n    return 2;\n}\n", "reorder", Some(80), Some("rs1:a")),
            item("int f(void) {\n    return 3;\n}\n", "reorder", None, None),
            item("int f(void) {\n    return 1;\n}\n", "reorder", Some(10), Some("rs1:base")), // equal to the base: skipped
            item("int f(void) {\n    return 4;\n}\n", "swap", Some(40), Some("rs1:base")),
        ];
        assert_eq!(write(&mut connection, 7, "scope1", &items, &Map::new()).unwrap(), 3);
        let row = |connection: &Connection, family: &str| -> (i64, i64, i64, i64, i64, i64, i64, String) {
            connection
                .query_row(
                    "SELECT attempted,no_edit,same_output,worse,failed,improved,elapsed_ms,last_edits FROM repair_input_effects WHERE family=?",
                    params![family],
                    |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?, row.get(4)?, row.get(5)?, row.get(6)?, row.get(7)?)),
                )
                .unwrap()
        };
        // two reorder trials: one worse (80 > 50) and one that did not compile; 12.5 ms rounds half to even (12) each
        let reorder = row(&connection, "reorder");
        assert_eq!((reorder.0, reorder.3, reorder.4, reorder.5, reorder.6), (2, 1, 1, 0, 24));
        let swap = row(&connection, "swap");
        assert_eq!((swap.0, swap.2, swap.5), (1, 1, 1)); // same output as the base, and it improved (40 < 50)
        assert!(swap.7.starts_with("[{\"before_start\": "));
        let saved: String = connection.query_row("SELECT value FROM settings WHERE key='agent-output-history:7'", [], |row| row.get(0)).unwrap();
        let value: Value = serde_json::from_str(&saved).unwrap();
        assert_eq!(value["scope"], "scope1");
        assert_eq!(value["history"].as_array().unwrap().len(), 2); // the two that compiled and missed
        // a second batch adds to the same rows and replaces a repeated digest
        write(&mut connection, 7, "scope1", &items[..1], &Map::new()).unwrap();
        assert_eq!(row(&connection, "reorder").0, 3);
        let value: Value = serde_json::from_str(&connection.query_row("SELECT value FROM settings WHERE key='agent-output-history:7'", [], |row| row.get::<_, String>(0)).unwrap()).unwrap();
        assert_eq!(value["history"].as_array().unwrap().len(), 2);
        // another scope starts the history again
        write(&mut connection, 7, "scope2", &items[..1], &Map::new()).unwrap();
        let value: Value = serde_json::from_str(&connection.query_row("SELECT value FROM settings WHERE key='agent-output-history:7'", [], |row| row.get::<_, String>(0)).unwrap()).unwrap();
        assert_eq!((value["scope"].as_str(), value["history"].as_array().unwrap().len()), (Some("scope2"), 1));
    }

    #[test]
    fn two_writers_at_once_lose_nothing() {
        let (_folder, path) = database();
        let handles: Vec<_> = (0..4)
            .map(|worker| {
                let path = path.clone();
                std::thread::spawn(move || {
                    let mut connection = open(&path).unwrap();
                    for round in 0..10 {
                        let source = format!("int f(void) {{\n    return {};\n}}\n", 100 + worker * 100 + round);
                        write(&mut connection, 7, "s", &[item(&source, "reorder", Some(80), Some(&format!("rs1:{worker}-{round}")))], &Map::new()).unwrap();
                    }
                })
            })
            .collect();
        for handle in handles {
            handle.join().unwrap();
        }
        let connection = open(&path).unwrap();
        let attempted: i64 = connection.query_row("SELECT attempted FROM repair_input_effects WHERE family='reorder'", [], |row| row.get(0)).unwrap();
        assert_eq!(attempted, 40);
        let value: Value = serde_json::from_str(&connection.query_row("SELECT value FROM settings WHERE key='agent-output-history:7'", [], |row| row.get::<_, String>(0)).unwrap()).unwrap();
        assert_eq!(value["history"].as_array().unwrap().len(), HISTORY); // 40 candidates, the newest 24 kept, none torn
    }

    fn improvement_database() -> (Folder, std::path::PathBuf) {
        static COUNT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let folder = Folder(std::env::temp_dir().join(format!("deep-imp-{}-{}", std::process::id(), COUNT.fetch_add(1, std::sync::atomic::Ordering::Relaxed))));
        std::fs::create_dir_all(&folder.0).unwrap();
        let path = folder.0.join("project.sqlite3");
        let connection = Connection::open(&path).unwrap();
        connection
            .execute_batch(
                "PRAGMA journal_mode=WAL;
                 CREATE TABLE text_payloads(hash TEXT PRIMARY KEY, payload BLOB NOT NULL, raw_bytes INTEGER NOT NULL);
                 CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                 CREATE TABLE context_versions(project_id INTEGER, version INTEGER, header TEXT, PRIMARY KEY(project_id, version));
                 CREATE TABLE functions(
                     id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, name TEXT NOT NULL, n_insns INTEGER,
                     status TEXT NOT NULL DEFAULT 'open', best_score INTEGER, best_source TEXT, best_agent_id INTEGER,
                     attempts INTEGER NOT NULL DEFAULT 0, last_checked REAL, last_improved REAL
                 );
                 CREATE TABLE attempts(
                     id INTEGER PRIMARY KEY, function_id INTEGER, agent_id INTEGER, score INTEGER, compiled INTEGER,
                     context_version INTEGER, source TEXT, source_hash TEXT, source_digest TEXT, created_at REAL,
                     via TEXT, handoff_inputs TEXT, diff_digest TEXT, score_before INTEGER, score_improved INTEGER, steering TEXT
                 );
                 INSERT INTO context_versions VALUES(1, 5, '/* h */');
                 INSERT INTO functions(id, project_id, name, n_insns, status, best_score, best_source, attempts)
                 VALUES(7, 1, 'f', 10, 'open', 100, 'int f(void) {\n    return 1;\n}\n', 2);",
            )
            .unwrap();
        (folder, path)
    }

    #[test]
    fn commit_improvement_writes_attempt_updates_function_and_packs_large_source_payload() {
        let (_folder, path) = improvement_database();
        let mut connection = open(&path).unwrap();
        // 1) Small source (< 512 bytes) with trial evidence in the same transaction
        let small = "int f(void) {\n    return 2;\n}\n";
        let trial_item = serde_json::json!({
            "source": small, "family": "reorder", "base": sha("int f(void) {\n    return 1;\n}\n"),
            "score": 60, "baseline": 100, "output": "rs1:small", "prior": "rs1:base", "elapsed_ms": 14.0
        });
        let bases = Map::new();
        let imp = Improvement {
            function_id: 7,
            agent_id: Some(42),
            score: 60,
            source: small,
            context_version: Some(5),
            trial: Some(("scope1", &trial_item, &bases)),
        };
        let outcome = commit_improvement(&mut connection, &imp).unwrap();
        assert_eq!(outcome, CommitOutcome::Improved { attempt_id: 1, score_before: Some(100) });
        let (best_score, best_source, best_agent, attempts_cnt): (i64, String, i64, i64) = connection
            .query_row("SELECT best_score, best_source, best_agent_id, attempts FROM functions WHERE id=7", [], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))
            })
            .unwrap();
        assert_eq!((best_score, best_source.as_str(), best_agent, attempts_cnt), (60, small, 42, 3));
        let (a_score, a_ctx, a_via, a_before, a_imp): (i64, i64, String, i64, i64) = connection
            .query_row("SELECT score, context_version, via, score_before, score_improved FROM attempts WHERE id=1", [], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?))
            })
            .unwrap();
        assert_eq!((a_score, a_ctx, a_via.as_str(), a_before, a_imp), (60, 5, "permuter", 100, 1));
        let improved_trials: i64 = connection
            .query_row("SELECT improved FROM repair_input_effects WHERE function_id=7 AND family='reorder'", [], |r| r.get(0))
            .unwrap();
        assert_eq!(improved_trials, 1);

        // 2) Large source (>= 512 bytes): packed into text_payloads with 32-byte binary blob in functions.best_source
        let large = format!("int f(void) {{\n{}    return 3;\n}}\n", "    int x = 1;\n".repeat(45));
        assert!(large.len() >= LARGE_TEXT_MIN_BYTES);
        let imp_large = Improvement {
            function_id: 7,
            agent_id: Some(42),
            score: 20,
            source: &large,
            context_version: Some(6),
            trial: None,
        };
        let outcome = commit_improvement(&mut connection, &imp_large).unwrap();
        assert_eq!(outcome, CommitOutcome::Improved { attempt_id: 2, score_before: Some(60) });
        let stored_blob: Vec<u8> = connection.query_row("SELECT best_source FROM functions WHERE id=7", [], |r| r.get(0)).unwrap();
        assert_eq!(stored_blob.len(), 32);
        let digest_hex = sha(&large);
        let stored_hex: String = stored_blob.iter().map(|b| format!("{b:02x}")).collect();
        assert_eq!(stored_hex, digest_hex);
        let (packed, raw_bytes): (Vec<u8>, i64) = connection
            .query_row("SELECT payload, raw_bytes FROM text_payloads WHERE hash=?1", params![digest_hex], |r| Ok((r.get(0)?, r.get(1)?)))
            .unwrap();
        assert_eq!(raw_bytes as usize, large.len());
        let mut inflated = String::new();
        std::io::Read::read_to_string(&mut flate2::read::ZlibDecoder::new(&packed[..]), &mut inflated).unwrap();
        assert_eq!(inflated, large);
        let (a_source, a_hash): (Option<String>, Option<String>) = connection
            .query_row("SELECT source, source_hash FROM attempts WHERE id=2", [], |r| Ok((r.get(0)?, r.get(1)?)))
            .unwrap();
        assert_eq!((a_source, a_hash.as_deref()), (None, Some(digest_hex.as_str())));
    }

    #[test]
    fn commit_improvement_guards_against_stale_scores_matched_functions_and_reported_candidates() {
        let (_folder, path) = improvement_database();
        let mut connection = open(&path).unwrap();
        // Exact match (score == 0) is rejected by commit_improvement
        assert!(commit_improvement(&mut connection, &Improvement {
            function_id: 7, agent_id: Some(1), score: 0, source: "int f(void) { return 0; }", context_version: Some(5), trial: None,
        }).is_err());

        // Stale score (120 >= current best 100): attempt recorded with score_improved=0, functions.best_* untouched
        let stale = commit_improvement(&mut connection, &Improvement {
            function_id: 7, agent_id: Some(1), score: 120, source: "int f(void) { return 9; }", context_version: Some(5), trial: None,
        }).unwrap();
        assert_eq!(stale, CommitOutcome::Stale { attempt_id: 1, current_best: Some(100) });
        let best_score: i64 = connection.query_row("SELECT best_score FROM functions WHERE id=7", [], |r| r.get(0)).unwrap();
        assert_eq!(best_score, 100);
        let score_improved: i64 = connection.query_row("SELECT score_improved FROM attempts WHERE id=1", [], |r| r.get(0)).unwrap();
        assert_eq!(score_improved, 0);

        // Reported candidate in candidate-quality:7 -> CommitOutcome::Reported, nothing written
        let bad_src = "int f(void) { return 77; }";
        connection
            .execute(
                "INSERT INTO settings VALUES(?1, ?2)",
                params!["candidate-quality:7", serde_json::json!([{"source_hash": sha(bad_src), "review": "pending"}]).to_string()],
            )
            .unwrap();
        let rep = commit_improvement(&mut connection, &Improvement {
            function_id: 7, agent_id: Some(1), score: 10, source: bad_src, context_version: Some(5), trial: None,
        }).unwrap();
        assert_eq!(rep, CommitOutcome::Reported);
        let best_score: i64 = connection.query_row("SELECT best_score FROM functions WHERE id=7", [], |r| r.get(0)).unwrap();
        assert_eq!(best_score, 100);

        // Concurrent match (status='matched') -> CommitOutcome::NotOpen, nothing written
        connection.execute("UPDATE functions SET status='matched', best_score=0 WHERE id=7", []).unwrap();
        let not_open = commit_improvement(&mut connection, &Improvement {
            function_id: 7, agent_id: Some(1), score: 5, source: "int f(void) { return 5; }", context_version: Some(5), trial: None,
        }).unwrap();
        assert_eq!(not_open, CommitOutcome::NotOpen { status: "matched".into() });
        let count: i64 = connection.query_row("SELECT COUNT(*) FROM attempts", [], |r| r.get(0)).unwrap();
        assert_eq!(count, 1, "no attempt written after concurrent match");
    }
}
