//! The Rust search's durable memory of candidates already judged: the app's own `reuse_trials` table, under the app's own key.
//!
//! The "Try every known repair" pass gives each function a quick first look and then a full search, and a function is searched
//! again in later passes: every one of those runs proposed the same candidates and compiled them all again, because the search
//! only remembered what it had seen in its own process. The Python search already skipped them (`deep_permuter._score_current`:
//! `search_history.signature(agent_tokens.target_scope(...), source)` in `reuse_trials`). This is the same table and the same
//! key, `deep-v1:` + sha256(scope + source), so a miss either search judged is a miss the other does not compile again.
//!
//! The scope is Python's to compute (`--trial-scope`, `agent_tokens.target_scope` of the saved C): it covers the target, the
//! compiler profile and flags, the header and the imported build inputs, so any change to them gives another key and an old
//! result is never reused. Python computes a scope per candidate, which also covers the matched callees the candidate's own
//! source names; this one is the saved C's. They are the same key for a candidate that names the same callees (every repair the
//! library makes but a call it adds), and for the others this is a key Python never reads.
//!
//! What is kept: a natively judged miss that compiled (score above 0), as the plain score Python writes. What is never kept: a
//! match (it always goes to the app's judge), and a candidate that did not compile (the native judge cannot tell a compiler's
//! "no" from a timeout under load, and a timeout must not stop a later run from trying it). A hit worse than or equal to the
//! best so far is reported to the engine without compiling, so the search still steers by it; a cached result better than the
//! best is judged again (Python's rule: "better cached results are rejudged before being kept").
//! The table is bounded by the app's own pruning (`database_storage`, `search_history.prune`).

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

use rusqlite::{params, Connection, OpenFlags, OptionalExtension, TransactionBehavior};
use serde_json::Value;
use sha2::{Digest, Sha256};

/// Written in groups: one transaction per this many misses (and the rest when the search ends).
const FLUSH: usize = 32;
const REASON: &str = "deep function search (rust)";
/// `store.py`'s table with `feedback` (a migration adds it to older databases), for a database that has neither.
const SCHEMA: &str = "CREATE TABLE IF NOT EXISTS reuse_trials(function_id INTEGER NOT NULL, signature TEXT NOT NULL,
 outcome TEXT NOT NULL, reason TEXT NOT NULL, feedback TEXT NOT NULL DEFAULT '{}', PRIMARY KEY(function_id, signature))";

/// `search_history.signature`.
pub fn signature(scope: &str, source: &str) -> String {
    let digest = Sha256::new().chain_update(scope.as_bytes()).chain_update(source.as_bytes()).finalize();
    format!("deep-v1:{}", digest.iter().map(|byte| format!("{byte:02x}")).collect::<String>())
}

/// A cached result: its score and, when Python kept them, the diff rows the engine steers by.
#[derive(Debug, Clone, PartialEq)]
pub struct Hit {
    pub score: i64,
    pub rows: Option<Vec<[String; 3]>>,
}

pub struct TrialCache {
    path: PathBuf,
    scope: String,
    function_id: i64,
    reader: Mutex<Option<Connection>>,
    pending: Mutex<Vec<(String, i64)>>,
}

impl TrialCache {
    pub fn new(path: &Path, function_id: i64, scope: &str) -> TrialCache {
        TrialCache { path: path.to_path_buf(), scope: scope.to_string(), function_id, reader: Mutex::new(None), pending: Mutex::new(vec![]) }
    }

    /// The score this source had in this scope, if a search judged it a miss before (this run's unwritten misses included).
    pub fn lookup(&self, source: &str) -> Option<Hit> {
        let key = signature(&self.scope, source);
        if let Some((_, score)) = self.pending.lock().unwrap().iter().find(|(pending, _)| *pending == key) {
            return Some(Hit { score: *score, rows: None });
        }
        let mut reader = self.reader.lock().unwrap();
        if reader.is_none() {
            let connection = Connection::open_with_flags(&self.path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX).ok()?;
            let _ = connection.busy_timeout(Duration::from_secs(5));
            *reader = Some(connection);
        }
        let connection = reader.as_ref()?;
        let value = connection.query_row("SELECT feedback FROM reuse_trials WHERE function_id=?1 AND signature=?2",
            params![self.function_id, key], |row| Ok(crate::native::stored_text(connection, row.get_ref(0)?).flatten()))
            .optional().ok()??;
        parse(&value?)
    }

    /// Remember a natively judged miss. A match or a candidate without a score is never kept (see the module's comment).
    pub fn record(&self, source: &str, score: Option<i64>, matched: bool) {
        let Some(score) = score.filter(|score| *score > 0 && !matched) else { return };
        let full = {
            let mut pending = self.pending.lock().unwrap();
            pending.push((signature(&self.scope, source), score));
            pending.len() >= FLUSH
        };
        if full {
            self.flush();
        }
    }

    /// Write what is pending, in one transaction with the app's busy timeout. Advisory: a failure only loses the memory.
    pub fn flush(&self) {
        let items = std::mem::take(&mut *self.pending.lock().unwrap());
        if items.is_empty() {
            return;
        }
        let write = || -> Result<(), String> {
            let mut connection = crate::deep_records::open(&self.path)?;
            let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate).map_err(|error| error.to_string())?;
            transaction.execute(SCHEMA, []).map_err(|error| error.to_string())?;
            for (key, score) in &items {
                // Like `search_history._MISS`, a row that is already there is never made worse: an `exact` outcome stays, and so does
                // richer evidence (a blob, the app's storage of a long feedback with its diff rows). A plain score that differs is
                // refreshed. (`INSERT OR REPLACE` overwrote all of them.)
                transaction.execute("INSERT INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?1,?2,'miss',?3,?4)
                    ON CONFLICT(function_id,signature) DO UPDATE SET outcome=excluded.outcome, reason=excluded.reason, feedback=excluded.feedback
                    WHERE reuse_trials.outcome != 'exact' AND typeof(reuse_trials.feedback)='text' AND reuse_trials.feedback IS NOT excluded.feedback",
                    params![self.function_id, key, REASON, score.to_string()]).map_err(|error| error.to_string())?;
            }
            transaction.commit().map_err(|error| error.to_string())
        };
        if let Err(error) = write() {
            eprintln!("deep search: {} judged candidates were not remembered: {error}", items.len());
        }
    }
}

/// Python's feedback: a plain score, or `{"score": n, "rows": [[a, b, c], ...], ...}`. `null` (or anything else) is no hit.
fn parse(text: &str) -> Option<Hit> {
    match serde_json::from_str::<Value>(text).ok()? {
        Value::Number(number) => number.as_i64().filter(|score| *score > 0).map(|score| Hit { score, rows: None }),
        Value::Object(map) => {
            let score = map.get("score")?.as_i64().filter(|score| *score > 0)?;
            let rows = map.get("rows").and_then(Value::as_array).and_then(|rows| rows.iter().map(|row| {
                let row = row.as_array().filter(|row| row.len() == 3)?;
                Some([row[0].as_str()?.to_string(), row[1].as_str()?.to_string(), row[2].as_str()?.to_string()])
            }).collect::<Option<Vec<_>>>());
            Some(Hit { score, rows })
        }
        _ => None,
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    /// A scratch folder that goes away with the test (the crate has no tempfile dependency).
    pub struct Folder(PathBuf);
    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    pub fn database() -> (Folder, PathBuf) {
        static COUNT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let folder = Folder(std::env::temp_dir().join(format!("deep-trials-{}-{}", std::process::id(), COUNT.fetch_add(1, std::sync::atomic::Ordering::Relaxed))));
        std::fs::create_dir_all(&folder.0).unwrap();
        let path = folder.0.join("project.sqlite3");
        // the app's own table with its triggers: they call SQL functions the app registers (sql_functions.rs), so every write below proves a connection has them
        crate::sql_functions::open(&path).unwrap().execute_batch(crate::sql_functions::tests::APP_SCHEMA).unwrap();
        (folder, path)
    }

    #[test]
    fn the_key_is_pythons() {
        // search_history.signature('scope', 'int f;') in Python
        let expected = format!("deep-v1:{}", Sha256::digest(b"scopeint f;").iter().map(|b| format!("{b:02x}")).collect::<String>());
        assert_eq!(signature("scope", "int f;"), expected);
    }

    #[test]
    fn a_miss_is_remembered_across_processes_in_its_scope_only() {
        let (_folder, path) = database();
        let first = TrialCache::new(&path, 7, "scope-a");
        first.record("int f(void) { return 1; }", Some(40), false);
        assert_eq!(first.lookup("int f(void) { return 1; }").map(|hit| hit.score), Some(40)); // pending, not yet written
        first.flush();
        let again = TrialCache::new(&path, 7, "scope-a");
        assert_eq!(again.lookup("int f(void) { return 1; }"), Some(Hit { score: 40, rows: None }));
        assert_eq!(again.lookup("int f(void) { return 2; }"), None);
        // another compiler, header or target is another scope: nothing is reused
        assert_eq!(TrialCache::new(&path, 7, "scope-b").lookup("int f(void) { return 1; }"), None);
        assert_eq!(TrialCache::new(&path, 8, "scope-a").lookup("int f(void) { return 1; }"), None);
    }

    #[test]
    fn a_match_or_a_failed_compile_is_never_kept() {
        let (_folder, path) = database();
        let cache = TrialCache::new(&path, 1, "s");
        cache.record("matched", Some(0), true);
        cache.record("zero", Some(0), false);
        cache.record("failed", None, false);
        cache.flush();
        let count: i64 = Connection::open(&path).unwrap().query_row("SELECT COUNT(*) FROM reuse_trials", [], |row| row.get(0)).unwrap();
        assert_eq!(count, 0);
    }

    #[test]
    fn pythons_feedback_is_read_with_its_rows() {
        let (_folder, path) = database();
        let key = signature("s", "src");
        crate::sql_functions::open(&path).unwrap().execute("INSERT INTO reuse_trials VALUES(1,?1,'miss','x',?2)",
            params![key, r#"{"score":12,"rows":[["a","b","c"]],"output":"h"}"#]).unwrap();
        let hit = TrialCache::new(&path, 1, "s").lookup("src").unwrap();
        assert_eq!(hit, Hit { score: 12, rows: Some(vec![["a".into(), "b".into(), "c".into()]]) });
        assert_eq!(parse("null"), None);
    }
    #[test]
    fn a_miss_is_written_through_the_apps_triggers_even_when_it_is_the_first_write_to_a_fresh_connection() {
        // the failure a native search logged: "4 judged candidates were not remembered: no such function: payload_digest"
        let (_folder, path) = database();
        let cache = TrialCache::new(&path, 3, "scope");
        for score in [10, 20, 30, 40] {
            cache.record(&format!("int f(void) {{ return {score}; }}"), Some(score), false);
        }
        cache.flush();
        let count: i64 = Connection::open(&path).unwrap().query_row("SELECT COUNT(*) FROM reuse_trials WHERE function_id=3", [], |row| row.get(0)).unwrap();
        assert_eq!(count, 4);
    }

    #[test]
    fn a_native_miss_never_replaces_an_exact_row_or_richer_evidence_but_refreshes_a_stale_score() {
        let (_folder, path) = database();
        let writer = crate::sql_functions::open(&path).unwrap();
        let big = format!(r#"{{"score":12,"rows":[["{}","b","c"]],"output":"h"}}"#, "x".repeat(600)); // >= 512 bytes: the app stores it as a blob
        for (source, outcome, feedback) in [("exact", "exact", "5".to_string()), ("rich", "miss", big.clone()), ("stale", "miss", "99".to_string())] {
            writer.execute("INSERT INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(1,?1,?2,'earlier',?3)",
                params![signature("s", source), outcome, feedback]).unwrap();
        }
        let kind = |source: &str| -> (String, String, String) {
            writer.query_row("SELECT outcome, typeof(feedback), CASE WHEN typeof(feedback)='blob' THEN hex(feedback) ELSE feedback END FROM reuse_trials WHERE signature=?1", [signature("s", source)],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?))).unwrap()
        };
        assert_eq!(kind("rich").1, "blob", "the app's trigger moved the long feedback into text_payloads");
        let before = kind("rich");
        let cache = TrialCache::new(&path, 1, "s");
        for source in ["exact", "rich", "stale", "new"] {
            cache.record(source, Some(40), false);
        }
        cache.flush();
        assert_eq!(kind("exact"), ("exact".to_string(), "text".to_string(), "5".to_string()));
        assert_eq!(kind("rich"), before, "richer evidence is kept");
        assert_eq!(kind("stale"), ("miss".to_string(), "text".to_string(), "40".to_string()));
        assert_eq!(kind("new"), ("miss".to_string(), "text".to_string(), "40".to_string()));
        // the rows Python kept are still read with their diff rows through the payload
        assert_eq!(TrialCache::new(&path, 1, "s").lookup("rich").map(|hit| hit.score), Some(12));
    }
}
