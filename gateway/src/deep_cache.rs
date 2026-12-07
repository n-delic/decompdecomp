//! The deep searches' throwaway memory of candidates already compiled, in its own file beside each project database.
//!
//! `deep-v1` (one candidate source with the project's compiler) and `deep-profile-v1` (a source under another compiler
//! profile) rows only save compiles: a lost row is compiled again, and a match is always judged again by the app. They were
//! rows of the project database's `reuse_trials`, where they were most of its size (2.1 million rows, 1.2 GB with the key
//! index, in one project), mixed with work that matters. Here they are `<project>.sqlite3.deep-cache.sqlite3`: the user can
//! delete that file at any time, even while the app runs (`Cache` sees the file go and starts a new one), and nothing of the
//! project's own is lost.
//!
//! Stored compactly: the signature's digest as 32 bytes and its kind as a number (the text was `deep-v1:` + 64 hex digits,
//! twice, with the key index), the reason as a number in `reasons` (the same few strings on every row), the table without a
//! rowid (no second copy of the key), and a feedback of 512 bytes or more once in `payloads`, compressed, however many trials
//! share it (939,000 trials of one project shared 69,500 of them).
//!
//! Python reaches it through `decomp-mcp-gateway deep-cache --db PATH` (`serve`, one JSON request per line, app/deep_cache.py);
//! the Rust deep search through `deep_trials::TrialCache`.

use std::io::{BufRead, Write as _};
use std::path::{Path, PathBuf};
use std::time::Duration;

use flate2::read::ZlibDecoder;
use flate2::write::ZlibEncoder;
use flate2::Compression;
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

/// The kinds of trial kept here: the signature prefixes Python and Rust write (`search_history.signature`, `deep_profiles`).
pub const KINDS: [(&str, i64); 2] = [("deep-v1", 1), ("deep-profile-v1", 2)];
/// A feedback this long or longer is stored once in `payloads`, as the project database's triggers did.
const INLINE: usize = 512;
/// Python's `search_history.MAX_DETAIL_BYTES`: a feedback bigger than this keeps only its score and output.
const MAX_FEEDBACK: usize = 16 * 1024;
const BUSY: Duration = Duration::from_secs(10);
const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS reasons(id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS payloads(hash BLOB PRIMARY KEY, data BLOB NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS trials(function_id INTEGER NOT NULL, kind INTEGER NOT NULL, key BLOB NOT NULL,
  outcome INTEGER NOT NULL, reason INTEGER NOT NULL, feedback NOT NULL, PRIMARY KEY(function_id, kind, key)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS trials_payload ON trials(feedback) WHERE typeof(feedback)='blob';";

/// The cache file of a project database.
pub fn path_for(project_db: &Path) -> PathBuf {
    let mut name = project_db.as_os_str().to_owned();
    name.push(".deep-cache.sqlite3");
    PathBuf::from(name)
}

/// A trial's key in the table: the signature's sha256 as 32 bytes, or (for a signature whose rest is not one, which only
/// tests and older callers write) the rest as text. SQLite keeps the two apart by type, so neither can be the other.
#[derive(Debug, Clone, PartialEq)]
pub enum Key {
    Digest([u8; 32]),
    Text(String),
}

impl rusqlite::ToSql for Key {
    fn to_sql(&self) -> rusqlite::Result<rusqlite::types::ToSqlOutput<'_>> {
        Ok(match self {
            Key::Digest(bytes) => rusqlite::types::ToSqlOutput::Borrowed(rusqlite::types::ValueRef::Blob(bytes)),
            Key::Text(text) => rusqlite::types::ToSqlOutput::Borrowed(rusqlite::types::ValueRef::Text(text.as_bytes())),
        })
    }
}

/// `deep-v1:<rest>` as (kind, key); None for a signature of any other kind (those stay in the project database).
pub fn parse_signature(signature: &str) -> Option<(i64, Key)> {
    let (prefix, rest) = signature.split_once(':')?;
    let kind = KINDS.iter().find(|(name, _)| *name == prefix)?.1;
    let mut key = [0u8; 32];
    let digest = rest.len() == 64 && rest.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)) && key.iter_mut().enumerate()
        .all(|(index, byte)| u8::from_str_radix(&rest[index * 2..index * 2 + 2], 16).map(|value| *byte = value).is_ok());
    Some((kind, if digest { Key::Digest(key) } else { Key::Text(rest.to_string()) }))
}

pub fn signature(kind: i64, key: &rusqlite::types::Value) -> String {
    let prefix = KINDS.iter().find(|(_, number)| *number == kind).map(|(name, _)| *name).unwrap_or("deep-v1");
    match key {
        rusqlite::types::Value::Blob(bytes) => format!("{prefix}:{}", bytes.iter().map(|byte| format!("{byte:02x}")).collect::<String>()),
        rusqlite::types::Value::Text(text) => format!("{prefix}:{text}"),
        other => format!("{prefix}:{other:?}"),
    }
}

fn outcome_code(outcome: &str) -> i64 {
    match outcome {
        "exact" => 3,
        "compile_failed" => 2,
        _ => 1,
    }
}

fn outcome_name(code: i64) -> &'static str {
    match code {
        3 => "exact",
        2 => "compile_failed",
        _ => "miss",
    }
}

/// How a write treats a row that is already there.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Mode {
    /// Always replace (a profile probe's verdict).
    Replace,
    /// Python's miss: never replace an exact row; otherwise take the new one.
    Miss,
    /// The Rust search's plain score: never replace an exact row or a stored diff (a payload), only a plain score.
    Native,
}

impl Mode {
    fn parse(text: &str) -> Option<Mode> {
        match text {
            "replace" => Some(Mode::Replace),
            "miss" => Some(Mode::Miss),
            "native" => Some(Mode::Native),
            _ => None,
        }
    }
}

/// One trial to write.
pub struct Row {
    pub function_id: i64,
    pub signature: String,
    pub outcome: String,
    pub reason: String,
    pub feedback: String,
}

/// A stored trial: its outcome and its feedback text.
#[derive(Debug, Clone, PartialEq)]
pub struct Stored {
    pub outcome: &'static str,
    pub feedback: String,
}

pub struct Cache {
    path: PathBuf,
    connection: Option<(Connection, Identity)>,
}

/// Which file a connection has open: a deleted or replaced file is another identity, and the cache starts again with it.
#[derive(Clone, Copy, PartialEq, Debug)]
struct Identity(u64, u64);

fn identity(path: &Path) -> Option<Identity> {
    let metadata = std::fs::metadata(path).ok()?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        Some(Identity(metadata.dev(), metadata.ino()))
    }
    #[cfg(not(unix))]
    {
        // Windows does not let an open file be deleted, so the file seen is the file opened.
        let _ = metadata;
        Some(Identity(0, 0))
    }
}

impl Cache {
    pub fn new(path: &Path) -> Cache {
        Cache { path: path.to_path_buf(), connection: None }
    }

    /// The open connection, opened again when the file was deleted or replaced since.
    fn connection(&mut self) -> Result<&mut Connection, String> {
        // an in-memory cache (the app's in-memory test databases) has no file to have been deleted
        let memory = self.path.as_os_str() == ":memory:";
        let current = if memory { Some(Identity(0, 0)) } else { identity(&self.path) };
        if self.connection.as_ref().map(|(_, opened)| Some(*opened) != current).unwrap_or(true) {
            self.connection = None;
            let connection = Connection::open(&self.path).map_err(|error| format!("cannot open {}: {error}", self.path.display()))?;
            connection.busy_timeout(BUSY).map_err(|error| error.to_string())?;
            // A cache: losing the last moments of it to a power cut only means compiling those candidates again.
            connection.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;").map_err(|error| error.to_string())?;
            connection.execute_batch(SCHEMA).map_err(|error| error.to_string())?;
            let opened = if memory { Identity(0, 0) } else { identity(&self.path).ok_or_else(|| format!("{} vanished as it was opened", self.path.display()))? };
            self.connection = Some((connection, opened));
        }
        Ok(&mut self.connection.as_mut().unwrap().0)
    }

    /// The stored trials of `function_id` with these signatures (others are not in the cache).
    pub fn get(&mut self, function_id: i64, signatures: &[String]) -> Result<Vec<(String, Stored)>, String> {
        let connection = self.connection()?;
        let mut statement = connection.prepare_cached("SELECT outcome, feedback FROM trials WHERE function_id=?1 AND kind=?2 AND key=?3")
            .map_err(|error| error.to_string())?;
        let mut found = vec![];
        for text in signatures {
            let Some((kind, key)) = parse_signature(text) else { continue };
            let row = statement.query_row(params![function_id, kind, key], |row| Ok((row.get::<_, i64>(0)?, row.get::<_, rusqlite::types::Value>(1)?)))
                .optional().map_err(|error| error.to_string())?;
            if let Some((outcome, feedback)) = row {
                found.push((text.clone(), Stored { outcome: outcome_name(outcome), feedback: read_feedback(connection, feedback)? }));
            }
        }
        Ok(found)
    }

    /// Every miss and failed compile of `function_id`, as (signature, outcome, feedback): a feedback in `payloads` is None (`get`
    /// reads it when a trial needs it), so a function's snapshot stays small.
    pub fn misses(&mut self, function_id: i64) -> Result<Vec<(String, &'static str, Option<String>)>, String> {
        let connection = self.connection()?;
        let mut statement = connection.prepare_cached("SELECT kind, key, outcome, CASE WHEN typeof(feedback)='blob' THEN NULL ELSE feedback END
            FROM trials WHERE function_id=?1 AND outcome IN (1, 2)").map_err(|error| error.to_string())?;
        let rows = statement.query_map(params![function_id], |row| {
            Ok((signature(row.get(0)?, &row.get::<_, rusqlite::types::Value>(1)?), outcome_name(row.get(2)?), row.get::<_, Option<String>>(3)?))
        }).map_err(|error| error.to_string())?;
        rows.collect::<Result<Vec<_>, _>>().map_err(|error| error.to_string())
    }

    /// Write `rows` in one transaction; a row whose signature is not a cache kind is skipped. Returns how many were written.
    pub fn put(&mut self, rows: &[Row], mode: Mode) -> Result<usize, String> {
        if rows.is_empty() {
            return Ok(0);
        }
        let connection = self.connection()?;
        let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate).map_err(|error| error.to_string())?;
        let mut written = 0;
        {
            let mut reason_id = transaction.prepare_cached("INSERT INTO reasons(text) VALUES(?1) ON CONFLICT(text) DO UPDATE SET text=text RETURNING id")
                .map_err(|error| error.to_string())?;
            let mut existing = transaction.prepare_cached("SELECT outcome, typeof(feedback)='blob', reason, feedback FROM trials WHERE function_id=?1 AND kind=?2 AND key=?3")
                .map_err(|error| error.to_string())?;
            let mut payload = transaction.prepare_cached("INSERT OR IGNORE INTO payloads(hash, data) VALUES(?1, ?2)").map_err(|error| error.to_string())?;
            let mut write = transaction.prepare_cached("INSERT OR REPLACE INTO trials(function_id, kind, key, outcome, reason, feedback) VALUES(?1,?2,?3,?4,?5,?6)")
                .map_err(|error| error.to_string())?;
            for row in rows {
                let Some((kind, key)) = parse_signature(&row.signature) else { continue };
                let old = existing.query_row(params![row.function_id, kind, key], |found| {
                    Ok((found.get::<_, i64>(0)?, found.get::<_, bool>(1)?, found.get::<_, i64>(2)?, found.get::<_, rusqlite::types::Value>(3)?))
                }).optional().map_err(|error| error.to_string())?;
                let keep = match (mode, &old) {
                    (Mode::Replace, _) | (_, None) => false,
                    (Mode::Miss, Some((outcome, ..))) => *outcome == 3,
                    (Mode::Native, Some((outcome, rich, ..))) => *outcome == 3 || *rich,
                };
                if keep {
                    continue;
                }
                let feedback = bounded(&row.feedback);
                let stored = if feedback.len() >= INLINE {
                    rusqlite::types::Value::Blob(Sha256::digest(feedback.as_bytes()).to_vec())
                } else {
                    rusqlite::types::Value::Text(feedback.clone())
                };
                let reason: i64 = reason_id.query_row(params![row.reason], |found| found.get(0)).map_err(|error| error.to_string())?;
                // the same verdict again (a search reading back what it wrote) is not a write: the old SQL skipped it too
                if matches!(&old, Some((outcome, _, old_reason, old_feedback)) if *outcome == outcome_code(&row.outcome) && *old_reason == reason && *old_feedback == stored) {
                    continue;
                }
                if let rusqlite::types::Value::Blob(hash) = &stored {
                    payload.execute(params![hash, compress(&feedback)?]).map_err(|error| error.to_string())?;
                }
                write.execute(params![row.function_id, kind, key, outcome_code(&row.outcome), reason, stored]).map_err(|error| error.to_string())?;
                written += 1;
            }
        }
        transaction.commit().map_err(|error| error.to_string())?;
        Ok(written)
    }

    /// Forget every function not in `keep` (the functions still open), and the payloads no trial uses any more.
    /// Returns (trials removed, payloads removed). Bounded transactions, so a search writing meanwhile waits little.
    pub fn prune(&mut self, keep: &[i64]) -> Result<(usize, usize), String> {
        let connection = self.connection()?;
        connection.execute_batch("CREATE TEMP TABLE IF NOT EXISTS keep(id INTEGER PRIMARY KEY); DELETE FROM temp.keep;").map_err(|error| error.to_string())?;
        {
            let mut insert = connection.prepare_cached("INSERT OR IGNORE INTO temp.keep VALUES(?1)").map_err(|error| error.to_string())?;
            for id in keep {
                insert.execute(params![id]).map_err(|error| error.to_string())?;
            }
        }
        let functions: Vec<i64> = {
            let mut statement = connection.prepare("SELECT DISTINCT function_id FROM trials WHERE function_id NOT IN (SELECT id FROM temp.keep)")
                .map_err(|error| error.to_string())?;
            let rows = statement.query_map([], |row| row.get(0)).map_err(|error| error.to_string())?;
            rows.collect::<Result<_, _>>().map_err(|error| error.to_string())?
        };
        let mut trials = 0;
        for function in functions {
            trials += connection.execute("DELETE FROM trials WHERE function_id=?1", params![function]).map_err(|error| error.to_string())?;
        }
        let mut payloads = 0;
        loop {
            let removed = connection.execute("DELETE FROM payloads WHERE hash IN (SELECT hash FROM payloads p WHERE NOT EXISTS
                (SELECT 1 FROM trials t WHERE typeof(t.feedback)='blob' AND t.feedback=p.hash) LIMIT 2000)", []).map_err(|error| error.to_string())?;
            payloads += removed;
            if removed == 0 {
                break;
            }
        }
        Ok((trials, payloads))
    }

    /// Rows, payloads and the file's size: what Settings shows.
    pub fn stats(&mut self) -> Result<Value, String> {
        let connection = self.connection()?;
        let count = |sql: &str| -> Result<i64, String> { connection.query_row(sql, [], |row| row.get(0)).map_err(|error| error.to_string()) };
        let trials = count("SELECT COUNT(*) FROM trials")?;
        let payloads = count("SELECT COUNT(*) FROM payloads")?;
        let bytes = count("SELECT page_count*page_size FROM pragma_page_count(), pragma_page_size()")?;
        Ok(json!({"trials": trials, "payloads": payloads, "bytes": bytes}))
    }
}

/// Python's `search_history.feedback`: a feedback too large to keep keeps its score and output only.
fn bounded(feedback: &str) -> String {
    if feedback.len() <= MAX_FEEDBACK {
        return feedback.to_string();
    }
    match serde_json::from_str::<Value>(feedback) {
        Ok(Value::Object(map)) => {
            let kept: serde_json::Map<String, Value> = map.into_iter().filter(|(key, _)| key == "score" || key == "output").collect();
            Value::Object(kept).to_string()
        }
        _ => feedback.to_string(),
    }
}

fn compress(text: &str) -> Result<Vec<u8>, String> {
    let mut encoder = ZlibEncoder::new(Vec::new(), Compression::new(6));
    encoder.write_all(text.as_bytes()).map_err(|error| error.to_string())?;
    encoder.finish().map_err(|error| error.to_string())
}

fn read_feedback(connection: &Connection, value: rusqlite::types::Value) -> Result<String, String> {
    match value {
        rusqlite::types::Value::Text(text) => Ok(text),
        rusqlite::types::Value::Blob(hash) => {
            let data: Option<Vec<u8>> = connection.query_row("SELECT data FROM payloads WHERE hash=?1", params![hash], |row| row.get(0))
                .optional().map_err(|error| error.to_string())?;
            let Some(data) = data else { return Ok("null".to_string()) };
            let mut text = String::new();
            std::io::Read::read_to_string(&mut ZlibDecoder::new(&data[..]), &mut text).map_err(|error| error.to_string())?;
            Ok(text)
        }
        rusqlite::types::Value::Integer(number) => Ok(number.to_string()),
        _ => Ok("null".to_string()),
    }
}

fn rows(value: &Value) -> Result<Vec<Row>, String> {
    value.as_array().ok_or("`rows` is missing")?.iter().map(|row| {
        let item = row.as_array().filter(|item| item.len() == 5).ok_or("a row is [function, signature, outcome, reason, feedback]")?;
        Ok(Row {
            function_id: item[0].as_i64().ok_or("a row's function is not a number")?,
            signature: item[1].as_str().ok_or("a row's signature is not text")?.to_string(),
            outcome: item[2].as_str().unwrap_or("miss").to_string(),
            reason: item[3].as_str().unwrap_or("").to_string(),
            feedback: item[4].as_str().map(str::to_string).unwrap_or_else(|| item[4].to_string()),
        })
    }).collect()
}

fn answer(cache: &mut Cache, request: &Value) -> Result<Value, String> {
    let function = || request["function"].as_i64().ok_or("`function` is missing");
    match request["op"].as_str().unwrap_or("") {
        "get" => {
            let signatures: Vec<String> = request["signatures"].as_array().ok_or("`signatures` is missing")?
                .iter().filter_map(|item| item.as_str().map(str::to_string)).collect();
            let found = cache.get(function()?, &signatures)?;
            Ok(json!({"rows": found.into_iter().map(|(text, stored)| (text, json!([stored.outcome, stored.feedback])))
                .collect::<serde_json::Map<_, _>>()}))
        }
        "misses" => Ok(json!({"misses": cache.misses(function()?)?})),
        "put" => {
            let mode = Mode::parse(request["mode"].as_str().unwrap_or("miss")).ok_or("`mode` is replace, miss or native")?;
            Ok(json!({"written": cache.put(&rows(&request["rows"])?, mode)?}))
        }
        "prune" => {
            let keep: Vec<i64> = request["keep"].as_array().ok_or("`keep` is missing")?.iter().filter_map(Value::as_i64).collect();
            let (trials, payloads) = cache.prune(&keep)?;
            Ok(json!({"trials": trials, "payloads": payloads}))
        }
        "stats" => cache.stats(),
        other => Err(format!("unknown op {other:?}")),
    }
}

/// `decomp-mcp-gateway deep-cache --db PATH`: one JSON request per line on stdin, one answer per line on stdout
/// (`{"ok":true,...}` or `{"ok":false,"error":...}`), until stdin closes.
pub fn serve(args: &[String]) -> i32 {
    let path = match args {
        [flag, path] if flag == "--db" => PathBuf::from(path),
        _ => {
            eprintln!("usage: decomp-mcp-gateway deep-cache --db <project .sqlite3.deep-cache.sqlite3>");
            return 2;
        }
    };
    let mut cache = Cache::new(&path);
    let stdin = std::io::stdin();
    let mut stdout = std::io::stdout().lock();
    for line in stdin.lock().lines() {
        let Ok(line) = line else { break };
        if line.trim().is_empty() {
            continue;
        }
        let reply = match serde_json::from_str::<Value>(&line).map_err(|error| format!("not JSON: {error}")).and_then(|request| answer(&mut cache, &request)) {
            Ok(Value::Object(mut map)) => {
                map.insert("ok".into(), Value::Bool(true));
                Value::Object(map)
            }
            Ok(other) => json!({"ok": true, "value": other}),
            Err(error) => json!({"ok": false, "error": error}),
        };
        if writeln!(stdout, "{reply}").and_then(|_| stdout.flush()).is_err() {
            break;
        }
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    fn folder() -> crate::deep_trials::tests::Folder {
        crate::deep_trials::tests::database().0
    }

    fn row(function_id: i64, signature: &str, outcome: &str, feedback: &str) -> Row {
        Row { function_id, signature: signature.into(), outcome: outcome.into(), reason: "deep function search".into(), feedback: feedback.into() }
    }

    fn sig(byte: u8) -> String {
        format!("deep-v1:{}", format!("{byte:02x}").repeat(32))
    }

    #[test]
    fn signatures_round_trip_and_other_kinds_are_refused() {
        let text = format!("deep-profile-v1:{}", "ab".repeat(32));
        let (kind, key) = parse_signature(&text).unwrap();
        assert_eq!(key, Key::Digest([0xab; 32]));
        assert_eq!(signature(kind, &rusqlite::types::Value::Blob(vec![0xab; 32])), text);
        assert!(parse_signature(&format!("local-source-deep-profile-v1:{}", "ab".repeat(32))).is_none());
        assert_eq!(parse_signature("deep-v1:abc"), Some((1, Key::Text("abc".into()))));
        assert_eq!(parse_signature(&format!("deep-v1:{}", "AB".repeat(32))).unwrap().1, Key::Text("AB".repeat(32)));
    }

    #[test]
    fn a_text_key_and_a_digest_key_are_different_trials() {
        let dir = folder();
        let mut cache = Cache::new(&dir.path().join("c.sqlite3"));
        cache.put(&[row(1, "deep-v1:first", "miss", "1"), row(1, &sig(1), "miss", "2")], Mode::Miss).unwrap();
        assert_eq!(cache.get(1, &["deep-v1:first".to_string()]).unwrap()[0].1.feedback, "1");
        let misses: Vec<String> = cache.misses(1).unwrap().into_iter().map(|(text, _, _)| text).collect();
        assert!(misses.contains(&"deep-v1:first".to_string()) && misses.contains(&sig(1)));
    }

    #[test]
    fn a_trial_is_kept_compactly_and_read_back() {
        let dir = folder();
        let mut cache = Cache::new(&dir.path().join("p.sqlite3.deep-cache.sqlite3"));
        let rich = format!(r#"{{"score":12,"rows":[["{}","b","c"]],"output":"h"}}"#, "x".repeat(600));
        assert_eq!(cache.put(&[row(1, &sig(1), "miss", "40"), row(1, &sig(2), "miss", &rich), row(2, &sig(2), "miss", &rich)], Mode::Miss).unwrap(), 3);
        let found = cache.get(1, &[sig(1), sig(2), sig(3)]).unwrap();
        assert_eq!(found, vec![(sig(1), Stored { outcome: "miss", feedback: "40".into() }), (sig(2), Stored { outcome: "miss", feedback: rich.clone() })]);
        // the shared diff is stored once; the snapshot leaves it to `get`
        assert_eq!(cache.stats().unwrap()["payloads"], 1);
        assert_eq!(cache.misses(1).unwrap(), vec![(sig(1), "miss", Some("40".into())), (sig(2), "miss", None)]);
    }

    #[test]
    fn writes_never_lose_an_exact_row_and_native_scores_never_replace_a_diff() {
        let dir = folder();
        let mut cache = Cache::new(&dir.path().join("c.sqlite3"));
        let rich = format!(r#"{{"score":12,"rows":[["{}","b","c"]]}}"#, "x".repeat(600));
        cache.put(&[row(1, &sig(1), "exact", "0"), row(1, &sig(2), "miss", &rich), row(1, &sig(3), "miss", "99")], Mode::Replace).unwrap();
        cache.put(&[row(1, &sig(1), "miss", "5"), row(1, &sig(2), "miss", "40"), row(1, &sig(3), "miss", "40")], Mode::Native).unwrap();
        let found = cache.get(1, &[sig(1), sig(2), sig(3)]).unwrap();
        assert_eq!(found[0].1.outcome, "exact");
        assert_eq!(found[1].1.feedback, rich);
        assert_eq!(found[2].1.feedback, "40");
        cache.put(&[row(1, &sig(1), "miss", "5"), row(1, &sig(2), "miss", "41")], Mode::Miss).unwrap();
        let found = cache.get(1, &[sig(1), sig(2)]).unwrap();
        assert_eq!((found[0].1.outcome, found[1].1.feedback.as_str()), ("exact", "41"));
        cache.put(&[row(1, &sig(1), "miss", "5")], Mode::Replace).unwrap();
        assert_eq!(cache.get(1, &[sig(1)]).unwrap()[0].1.outcome, "miss");
    }

    #[test]
    fn the_same_verdict_again_is_not_a_write() {
        let dir = folder();
        let mut cache = Cache::new(&dir.path().join("c.sqlite3"));
        let rich = format!(r#"{{"score":12,"rows":[["{}","b","c"]]}}"#, "x".repeat(600));
        assert_eq!(cache.put(&[row(1, &sig(1), "miss", &rich), row(1, &sig(2), "miss", "5")], Mode::Miss).unwrap(), 2);
        assert_eq!(cache.put(&[row(1, &sig(1), "miss", &rich), row(1, &sig(2), "miss", "5")], Mode::Miss).unwrap(), 0);
        assert_eq!(cache.put(&[row(1, &sig(2), "miss", "6")], Mode::Miss).unwrap(), 1);
    }

    #[test]
    fn an_oversized_feedback_keeps_its_score_and_output() {
        let dir = folder();
        let mut cache = Cache::new(&dir.path().join("c.sqlite3"));
        let huge = format!(r#"{{"score":7,"output":"o","rows":[["{}","b","c"]]}}"#, "x".repeat(MAX_FEEDBACK));
        cache.put(&[row(1, &sig(1), "miss", &huge)], Mode::Miss).unwrap();
        let value: Value = serde_json::from_str(&cache.get(1, &[sig(1)]).unwrap()[0].1.feedback).unwrap();
        assert_eq!(value, json!({"score": 7, "output": "o"}));
    }

    #[test]
    fn pruning_keeps_open_functions_and_their_payloads_only() {
        let dir = folder();
        let mut cache = Cache::new(&dir.path().join("c.sqlite3"));
        let rich = |n: u8| format!(r#"{{"score":{n},"rows":[["{}","b","c"]]}}"#, "x".repeat(600));
        cache.put(&[row(1, &sig(1), "miss", &rich(1)), row(2, &sig(1), "miss", &rich(2)), row(3, &sig(1), "miss", "3")], Mode::Miss).unwrap();
        assert_eq!(cache.prune(&[1]).unwrap(), (2, 1));
        assert_eq!(cache.get(1, &[sig(1)]).unwrap().len(), 1);
        assert!(cache.get(2, &[sig(1)]).unwrap().is_empty());
        assert_eq!(cache.stats().unwrap()["payloads"], 1);
    }

    #[test]
    fn a_deleted_file_is_started_again_empty() {
        let dir = folder();
        let path = dir.path().join("c.sqlite3");
        let mut cache = Cache::new(&path);
        cache.put(&[row(1, &sig(1), "miss", "40")], Mode::Miss).unwrap();
        for suffix in ["", "-wal", "-shm"] {
            let _ = std::fs::remove_file(format!("{}{suffix}", path.display()));
        }
        assert!(cache.get(1, &[sig(1)]).unwrap().is_empty());
        cache.put(&[row(1, &sig(2), "miss", "41")], Mode::Miss).unwrap();
        assert!(path.is_file());
        assert_eq!(cache.get(1, &[sig(2)]).unwrap().len(), 1);
    }

    #[test]
    fn an_in_memory_cache_keeps_its_trials() {
        let mut cache = Cache::new(Path::new(":memory:"));
        cache.put(&[row(1, &sig(1), "miss", "40")], Mode::Miss).unwrap();
        assert_eq!(cache.get(1, &[sig(1)]).unwrap().len(), 1);
    }

    #[test]
    fn the_line_protocol_answers_each_request() {
        let dir = folder();
        let mut cache = Cache::new(&dir.path().join("c.sqlite3"));
        let put = json!({"op": "put", "mode": "miss", "rows": [[4, sig(9), "miss", "deep function search", "12"]]});
        assert_eq!(answer(&mut cache, &put).unwrap()["written"], 1);
        let got = answer(&mut cache, &json!({"op": "get", "function": 4, "signatures": [sig(9)]})).unwrap();
        assert_eq!(got["rows"][sig(9)], json!(["miss", "12"]));
        assert!(answer(&mut cache, &json!({"op": "nope"})).is_err());
    }
}
