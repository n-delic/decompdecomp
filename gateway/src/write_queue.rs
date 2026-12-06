//! Single-writer background SQLite write queue for cross-game attempt/miss batches.
//!
//! All Python subprocesses (`cross_game`, `library_sweep`, main app) can POST batches of
//! `cross_game_attempts` and `twin_misses` rows to `/internal/db-write`. The gateway responds
//! `202 Accepted` immediately while one Rust thread coalesces queued batches per database and
//! commits them in a single SQLite transaction, eliminating cross-process SQLite lock fights.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::mpsc;
use std::thread;
use std::time::Duration;

use rusqlite::{params, Connection};
use serde::Deserialize;

#[derive(Debug, Deserialize)]
pub struct AttemptRow(
    pub i64,    // project_id
    pub i64,    // function_id
    pub i64,    // source_project_id
    pub i64,    // source_function_id
    pub String, // outcome
    pub String, // reason
    pub f64,    // created_at
);

#[derive(Debug, Deserialize)]
pub struct MissRow(
    pub i64,    // function_id
    pub String, // source_hash
    pub i64,    // project_id
    pub f64,    // at
    pub String, // why
);

#[derive(Debug, Deserialize)]
pub struct WriteBatch {
    pub db_path: String,
    #[serde(default)]
    pub attempts: Vec<AttemptRow>,
    #[serde(default)]
    pub misses: Vec<MissRow>,
}

enum Command {
    Batch(PathBuf, Vec<AttemptRow>, Vec<MissRow>),
    Flush(mpsc::Sender<()>),
}

#[derive(Clone)]
pub struct WriteQueue {
    tx: mpsc::Sender<Command>,
    allowed_root: Option<PathBuf>,
}

impl WriteQueue {
    pub fn start(allowed_root: Option<PathBuf>) -> Self {
        let (tx, rx) = mpsc::channel::<Command>();
        let root = allowed_root.and_then(|p| p.canonicalize().ok());
        thread::Builder::new()
            .name("gateway-db-writer".into())
            .spawn(move || writer_loop(rx))
            .expect("spawn gateway-db-writer");
        Self { tx, allowed_root: root }
    }

    pub fn enqueue(&self, batch: WriteBatch) -> Result<(), &'static str> {
        let path = PathBuf::from(&batch.db_path);
        let canonical = path.canonicalize().map_err(|_| "database path not found")?;
        if let Some(root) = &self.allowed_root {
            if !canonical.starts_with(root) {
                return Err("database path outside allowed data directory");
            }
        }
        if batch.attempts.is_empty() && batch.misses.is_empty() {
            return Ok(());
        }
        self.tx
            .send(Command::Batch(canonical, batch.attempts, batch.misses))
            .map_err(|_| "writer stopped")
    }

    pub fn flush(&self) {
        let (done_tx, done_rx) = mpsc::channel();
        if self.tx.send(Command::Flush(done_tx)).is_ok() {
            let _ = done_rx.recv_timeout(Duration::from_secs(30));
        }
    }
}

fn writer_loop(rx: mpsc::Receiver<Command>) {
    while let Ok(first) = rx.recv() {
        let mut by_db: HashMap<PathBuf, (Vec<AttemptRow>, Vec<MissRow>)> = HashMap::new();
        let mut flushers: Vec<mpsc::Sender<()>> = Vec::new();
        let mut count = 0usize;

        let mut push = |cmd: Command, count: &mut usize| match cmd {
            Command::Batch(path, attempts, misses) => {
                *count += attempts.len() + misses.len();
                let entry = by_db.entry(path).or_default();
                entry.0.extend(attempts);
                entry.1.extend(misses);
            }
            Command::Flush(done) => flushers.push(done),
        };

        push(first, &mut count);
        while count < 512 {
            match rx.try_recv() {
                Ok(cmd) => push(cmd, &mut count),
                Err(_) => break,
            }
        }

        for (path, (attempts, misses)) in by_db {
            if let Err(err) = commit_batch(&path, &attempts, &misses) {
                eprintln!("[gateway-db-writer] commit failed for {}: {err}", path.display());
            }
        }
        for done in flushers {
            let _ = done.send(());
        }
    }
}

fn commit_batch(path: &Path, attempts: &[AttemptRow], misses: &[MissRow]) -> rusqlite::Result<()> {
    let mut conn = Connection::open(path)?;
    crate::sql_functions::register(&conn)?; // the triggers on the tables written here may call the app's SQL functions
    conn.busy_timeout(Duration::from_secs(30))?;
    let tx = conn.transaction()?;
    if !attempts.is_empty() {
        let mut stmt = tx.prepare_cached(
            "INSERT INTO cross_game_attempts(project_id,function_id,source_project_id,\
             source_function_id,outcome,reason,created_at) VALUES(?,?,?,?,?,?,?)",
        )?;
        for a in attempts {
            stmt.execute(params![a.0, a.1, a.2, a.3, a.4, a.5, a.6])?;
        }
    }
    if !misses.is_empty() {
        let mut stmt = tx.prepare_cached(
            "INSERT OR REPLACE INTO twin_misses(function_id,source_hash,project_id,at,why) \
             VALUES(?,?,?,?,?)",
        )?;
        for m in misses {
            stmt.execute(params![m.0, m.1, m.2, m.3, m.4])?;
        }
    }
    tx.commit()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn batches_and_flushes_attempts_and_misses() {
        let dir = std::env::temp_dir().join(format!("gw-write-test-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let db = dir.join("proj.sqlite3");
        let _ = std::fs::remove_file(&db);
        {
            let conn = Connection::open(&db).unwrap();
            conn.execute_batch(
                "CREATE TABLE cross_game_attempts(project_id INT, function_id INT, \
                 source_project_id INT, source_function_id INT, outcome TEXT, reason TEXT, created_at REAL);
                 CREATE TABLE twin_misses(function_id INT, source_hash TEXT, project_id INT, at REAL, why TEXT, \
                 PRIMARY KEY(function_id, source_hash));",
            )
            .unwrap();
        }
        let q = WriteQueue::start(Some(dir.clone()));
        for i in 0..5 {
            q.enqueue(WriteBatch {
                db_path: db.to_string_lossy().into_owned(),
                attempts: vec![AttemptRow(1, i, 2, i, "miss".into(), "why".into(), 1.0)],
                misses: vec![MissRow(i, format!("h{i}"), 1, 1.0, "why".into())],
            })
            .unwrap();
        }
        q.flush();
        let conn = Connection::open(&db).unwrap();
        let a_count: i64 = conn.query_row("SELECT COUNT(*) FROM cross_game_attempts", [], |r| r.get(0)).unwrap();
        let m_count: i64 = conn.query_row("SELECT COUNT(*) FROM twin_misses", [], |r| r.get(0)).unwrap();
        assert_eq!(a_count, 5);
        assert_eq!(m_count, 5);
        let _ = std::fs::remove_dir_all(&dir);
    }
}
