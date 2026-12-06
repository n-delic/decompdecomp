//! The Rust search's durable memory of candidates already judged: the app's deep-search cache (`deep_cache.rs`, its own file beside
//! the project database), under the app's own key.
//!
//! The "Try every known repair" pass gives each function a quick first look and then a full search, and a function is searched
//! again in later passes: every one of those runs proposed the same candidates and compiled them all again, because the search
//! only remembered what it had seen in its own process. The Python search already skipped them (`deep_permuter._score_current`:
//! `search_history.signature(agent_tokens.target_scope(...), source)`). This is the same cache and the same key, `deep-v1:` +
//! sha256(scope + source), so a miss either search judged is a miss the other does not compile again.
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
//! The cache is bounded by the app's own pruning (`search_history.prune_settled`), and the user may delete its file at any time.

use std::path::Path;
use std::sync::Mutex;

use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::deep_cache::{Cache, Mode, Row};

/// Written in groups: one transaction per this many misses (and the rest when the search ends).
const FLUSH: usize = 32;
const REASON: &str = "deep function search (rust)";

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
    scope: String,
    function_id: i64,
    cache: Mutex<Cache>,
    pending: Mutex<Vec<(String, i64)>>,
}

impl TrialCache {
    /// The cache of the project database at `project_db`.
    pub fn new(project_db: &Path, function_id: i64, scope: &str) -> TrialCache {
        TrialCache { scope: scope.to_string(), function_id, cache: Mutex::new(Cache::new(&crate::deep_cache::path_for(project_db))),
                     pending: Mutex::new(vec![]) }
    }

    /// The score this source had in this scope, if a search judged it a miss before (this run's unwritten misses included).
    pub fn lookup(&self, source: &str) -> Option<Hit> {
        let key = signature(&self.scope, source);
        if let Some((_, score)) = self.pending.lock().unwrap().iter().find(|(pending, _)| *pending == key) {
            return Some(Hit { score: *score, rows: None });
        }
        let found = self.cache.lock().unwrap().get(self.function_id, std::slice::from_ref(&key)).ok()?;
        let (_, stored) = found.into_iter().next()?;
        if stored.outcome != "miss" {
            return None;
        }
        parse(&stored.feedback)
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

    /// Write what is pending, in one transaction. Advisory: a failure only loses the memory. Like `search_history`'s misses, a row
    /// already there is never made worse: an `exact` outcome stays, and so does richer evidence (a stored diff).
    pub fn flush(&self) {
        let items = std::mem::take(&mut *self.pending.lock().unwrap());
        if items.is_empty() {
            return;
        }
        let rows: Vec<Row> = items.iter().map(|(key, score)| Row { function_id: self.function_id, signature: key.clone(), outcome: "miss".into(),
                                                                    reason: REASON.into(), feedback: score.to_string() }).collect();
        if let Err(error) = self.cache.lock().unwrap().put(&rows, Mode::Native) {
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
    impl Folder {
        pub fn path(&self) -> &Path {
            &self.0
        }
    }
    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }
    use std::path::PathBuf;

    pub fn database() -> (Folder, PathBuf) {
        static COUNT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let folder = Folder(std::env::temp_dir().join(format!("deep-trials-{}-{}", std::process::id(), COUNT.fetch_add(1, std::sync::atomic::Ordering::Relaxed))));
        std::fs::create_dir_all(&folder.0).unwrap();
        let path = folder.0.join("project.sqlite3");
        // the app's own tables with their triggers: they call SQL functions the app registers (sql_functions.rs)
        crate::sql_functions::open(&path).unwrap().execute_batch(crate::sql_functions::tests::APP_SCHEMA).unwrap();
        (folder, path)
    }

    fn cache_rows(path: &Path) -> i64 {
        let cache = crate::deep_cache::path_for(path);
        if !cache.is_file() {
            return 0;
        }
        rusqlite::Connection::open(cache).unwrap().query_row("SELECT COUNT(*) FROM trials", [], |row| row.get(0)).unwrap()
    }

    #[test]
    fn the_key_is_pythons() {
        // search_history.signature('scope', 'int f;') in Python
        let expected = format!("deep-v1:{}", Sha256::digest(b"scopeint f;").iter().map(|b| format!("{b:02x}")).collect::<String>());
        assert_eq!(signature("scope", "int f;"), expected);
    }

    #[test]
    fn a_miss_is_remembered_across_processes_in_its_scope_only_and_never_in_the_project_database() {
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
        let project: i64 = rusqlite::Connection::open(&path).unwrap().query_row("SELECT COUNT(*) FROM reuse_trials", [], |row| row.get(0)).unwrap();
        assert_eq!(project, 0);
        assert_eq!(cache_rows(&path), 1);
    }

    #[test]
    fn a_match_or_a_failed_compile_is_never_kept() {
        let (_folder, path) = database();
        let cache = TrialCache::new(&path, 1, "s");
        cache.record("matched", Some(0), true);
        cache.record("zero", Some(0), false);
        cache.record("failed", None, false);
        cache.flush();
        assert_eq!(cache_rows(&path), 0);
    }

    #[test]
    fn pythons_feedback_is_read_with_its_rows() {
        let (_folder, path) = database();
        let rich = format!(r#"{{"score":12,"rows":[["{}","b","c"]],"output":"h"}}"#, "a".repeat(600));
        Cache::new(&crate::deep_cache::path_for(&path)).put(&[Row { function_id: 1, signature: signature("s", "src"), outcome: "miss".into(),
            reason: "deep function search; path: x".into(), feedback: rich.clone() }], Mode::Miss).unwrap();
        let hit = TrialCache::new(&path, 1, "s").lookup("src").unwrap();
        assert_eq!(hit, Hit { score: 12, rows: Some(vec![["a".repeat(600), "b".into(), "c".into()]]) });
        assert_eq!(parse("null"), None);
        // a native score never replaces that diff
        let cache = TrialCache::new(&path, 1, "s");
        cache.record("src", Some(40), false);
        cache.flush();
        assert_eq!(TrialCache::new(&path, 1, "s").lookup("src").map(|hit| hit.score), Some(12));
    }
}
