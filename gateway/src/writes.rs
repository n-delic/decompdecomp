//! Simple write tools the gateway answers itself: `add_note` and `upvote_repair_example`.
//!
//! Both change only rows in the project's own database, and the app keeps nothing of them in memory (nothing is cached
//! from `notes`, `events` or `repair_example_votes`: the autosave finds a new note through the `progress_dirty`
//! triggers, which fire on this process's connection as on the app's, and every reader reads the tables). So the
//! gateway writes the rows the app would, in one transaction behind the app's cross-process writer admission
//! (`deep_records::Gate`, the `<database>.writer.lock` of writer_gate.py), and reports the call on standard output like
//! any call it answers (app/tool_reader.py `apply_report`), with a `write` entry the app acts on
//! (app/gateway_writes.py).
//!
//! What makes it safe:
//! - **Exactly once.** The app is asked (it answers the same call) only when nothing was written. A call that waited for
//!   a thread too long is cancelled before it starts (`PENDING` -> `CANCELLED`); one that has started finishes within
//!   its own bounded waits (`GATE` for the writer lock, `BUSY` for SQLite) and its result is used, never abandoned.
//! - **The app's rules, copied.** Every check the app's handler makes, and the SQL of `agent_notes.save` (the
//!   session's measured scores, the note it appends to), are here as they are in Python; whatever isn't a plain case
//!   (an empty note, the app's own bookkeeping notes, a function named any way but its exact stored name, a score that
//!   isn't an integer, a database error of any kind) is declined with nothing written, and the app answers.
//! - **Only when the app says so.** The helper must be in the routes' `writers`: no focused, automatic, asset, data,
//!   port or boundary assignment, no handshake pending, a session budget that isn't rotating; and the project is not a
//!   fork and not one the app is rechecking or sharing (`busy`), as for every native answer.
//! - **In order.** A helper with a call still running in the app (a release left behind) is answered by the app, so
//!   its calls keep their order.

use std::collections::HashMap;
use std::path::Path;
use std::sync::atomic::{AtomicU8, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use axum::http::HeaderMap;
use rusqlite::types::ValueRef;
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};

use crate::native::{Native, Served};
use crate::{bearer, Gateway};

pub const TOOLS: [&str; 2] = ["add_note", "upvote_repair_example"];

/// How long a write waits for another process's writer lock, and for SQLite's own lock: then it declines.
const GATE: Duration = Duration::from_secs(3);
const BUSY: Duration = Duration::from_secs(3);
/// How long the call may wait for a thread and its write before the app is asked instead (never after it started).
const START: Duration = Duration::from_secs(10);

/// network.NOTE_CHARS
const NOTE_CHARS: usize = 4000;
/// repair_search.MAX_ID
const MAX_ID: i64 = i64::MAX;

const PENDING: u8 = 0;
const STARTED: u8 = 1;
const CANCELLED: u8 = 2;

pub struct Writes {
    native: Arc<Native>,
    connections: Mutex<HashMap<String, Arc<Mutex<Connection>>>>,
}

impl Writes {
    pub fn new(native: Arc<Native>) -> Writes {
        Writes { native, connections: Mutex::new(HashMap::new()) }
    }

    fn connection(&self, path: &str) -> Option<Arc<Mutex<Connection>>> {
        let mut connections = self.connections.lock().unwrap();
        if let Some(found) = connections.get(path) {
            return Some(found.clone());
        }
        // with the app's SQL functions: the triggers of the tables written here may call them (sql_functions.rs)
        let connection = crate::sql_functions::open(Path::new(path)).ok()?;
        connection.busy_timeout(BUSY).ok()?;
        let shared = Arc::new(Mutex::new(connection));
        connections.insert(path.to_string(), shared.clone());
        Some(shared)
    }

    /// The answer, and what the app has to do for it, or None: nothing was written. Blocking.
    fn attempt(&self, state: &AtomicU8, auth: &str, tool: &str, arguments: &Value) -> Option<(Served, Value)> {
        let (routes, agent_id, agent_name, slug) = self.native.helper(auth, tool)?;
        if !routes.writers.contains(&agent_id) {
            return None;
        }
        let project = routes.projects.get(&slug)?;
        if project.fork {
            return None;
        }
        let plan = match tool {
            "add_note" => Plan::note(arguments)?,
            "upvote_repair_example" => Plan::vote(arguments)?,
            _ => return None,
        };
        let connection = self.connection(&project.db)?;
        let mut connection = connection.lock().unwrap();
        // The point of no return: a call the caller gave up on meanwhile is not started.
        if state.compare_exchange(PENDING, STARTED, Ordering::SeqCst, Ordering::SeqCst).is_err() {
            return None;
        }
        let db = Path::new(&project.db);
        let (text, write) = match plan {
            Plan::Note { text, function } => note(&mut connection, db, &slug, project.id, agent_id, &agent_name, &function, &text)?,
            Plan::Vote { id } => vote(&mut connection, db, project.id, agent_id, id)?,
        };
        Some((Served { text, agent_id, agent_name, slug }, write))
    }
}

enum Plan {
    Note { text: String, function: String },
    Vote { id: i64 },
}

/// Only these argument names: the app's own checks (and its errors) apply to any other.
fn only(arguments: &Value, names: &[&str]) -> bool {
    arguments.as_object().is_some_and(|o| o.len() == names.len() && o.keys().all(|k| names.contains(&k.as_str())))
}

impl Plan {
    /// tools.py `_add_note` and network.py `add_note` up to their writes: both arguments given, as strings.
    fn note(arguments: &Value) -> Option<Plan> {
        if !only(arguments, &["text", "function"]) {
            return None;
        }
        let text = arguments.get("text")?.as_str()?;
        let function = arguments.get("function")?.as_str()?;
        // (a blank name is the app's error; a name with spaces round it is resolved loosely by the app)
        if function.is_empty() || function != function.trim() || text.contains('\0') {
            return None;
        }
        // "empty note" is an error; the bookkeeping notes search_notes.boilerplate drops are answered "No function
        // findings to save."; the deep permuter's summary replaces its earlier one: all the app's.
        let stripped = py_strip(text);
        if stripped.is_empty()
            || text.starts_with("Deep permuter:")
            || stripped.contains("Deep permutation turn ended")
            || stripped.contains("Released because its agent stopped")
            || stripped.contains("max tries reached")
        {
            return None;
        }
        Some(Plan::Note { text: stripped.chars().take(NOTE_CHARS).collect(), function: function.to_string() })
    }

    /// repair_search.upvote: a positive integer, exactly one argument.
    fn vote(arguments: &Value) -> Option<Plan> {
        if !only(arguments, &["id"]) {
            return None;
        }
        let id = arguments.get("id")?;
        if !(id.is_i64() || id.is_u64()) {
            return None; // (a float or a string: the app's own validation)
        }
        let id = id.as_i64()?;
        (1..=MAX_ID).contains(&id).then_some(Plan::Vote { id })
    }
}

/// Python's `str.strip()`: Unicode whitespace, which also takes the four separators U+001C-U+001F.
fn py_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

fn py_strip(text: &str) -> &str {
    text.trim_matches(py_space)
}

fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

// ------------------------------------------------------------------------------------------------ add_note

/// An integer from a column, as Python's sqlite3 gives it: NULL is None; a real or text is not an integer, and the
/// app's arithmetic on it would differ (`Err`: decline).
fn integer(value: ValueRef) -> Result<Option<i64>, ()> {
    match value {
        ValueRef::Null => Ok(None),
        ValueRef::Integer(i) => Ok(Some(i)),
        _ => Err(()),
    }
}

/// A time from a column: an integer or a real.
fn moment(value: ValueRef) -> Result<f64, ()> {
    match value {
        ValueRef::Integer(i) => Ok(i as f64),
        ValueRef::Real(f) => Ok(f),
        _ => Err(()),
    }
}

/// `MIN(score)`/`MAX(created_at)` and the like: one value or NULL.
fn aggregate(db: &Connection, sql: &str, args: &[&dyn rusqlite::ToSql]) -> Result<Option<i64>, ()> {
    db.query_row(sql, args, |row| Ok(integer(row.get_ref(0)?))).map_err(declined)?
}

/// agent_notes.current_scores: the saved score at `at`, as both.
fn current_scores(db: &Connection, function: i64, at: f64) -> Result<(Option<i64>, Option<i64>), ()> {
    let score = aggregate(db, "SELECT MIN(score) FROM attempts WHERE function_id=? AND created_at<=?", params![function, at])?;
    Ok((score, score))
}

/// agent_notes.scores: the score before the helper's first scored try in [start, end] and its best in it.
fn scores(db: &Connection, function: i64, agent: i64, start: f64, end: f64, inputs: Option<&str>) -> Result<(Option<i64>, Option<i64>), ()> {
    let scope = if inputs.is_some() { " AND handoff_inputs=?" } else { "" };
    let first_sql = format!(
        "SELECT created_at,score_before,score FROM attempts WHERE function_id=? AND agent_id=? AND score IS NOT NULL \
         AND created_at BETWEEN ? AND ?{scope} ORDER BY created_at,id LIMIT 1"
    );
    let mut args: Vec<&dyn rusqlite::ToSql> = vec![&function, &agent, &start, &end];
    if let Some(inputs) = &inputs {
        args.push(inputs);
    }
    let first = db
        .query_row(&first_sql, args.as_slice(), |row| {
            Ok((moment(row.get_ref(0)?), integer(row.get_ref(1)?), integer(row.get_ref(2)?)))
        })
        .optional()
        .map_err(declined)?;
    let Some((created, before_note, score)) = first else {
        // (no scored try: the saved score when the window began, unless the inputs are named)
        return if inputs.is_none() { current_scores(db, function, start) } else { Ok((None, None)) };
    };
    let created = created?;
    let score = score?.ok_or(())?;
    let before_note = before_note?;
    let mut args: Vec<&dyn rusqlite::ToSql> = vec![&function, &created];
    if let Some(inputs) = &inputs {
        args.push(inputs);
    }
    let mut before = aggregate(db, &format!("SELECT MIN(score) FROM attempts WHERE function_id=? AND created_at<?{scope}"), args.as_slice())?;
    let mut args: Vec<&dyn rusqlite::ToSql> = vec![&function, &agent, &start, &end];
    if let Some(inputs) = &inputs {
        args.push(inputs);
    }
    let after = aggregate(
        db,
        &format!("SELECT MIN(score) FROM attempts WHERE function_id=? AND agent_id=? AND created_at BETWEEN ? AND ?{scope}"),
        args.as_slice(),
    )?;
    if before.is_none() {
        before = Some(match before_note {
            Some(value) if inputs.is_none() => value,
            _ => score,
        });
    }
    let (before, after) = (before.ok_or(())?, after.ok_or(())?); // (Python's min(before, None) is an error)
    Ok((Some(before), Some(before.min(after))))
}

/// agent_notes.note_scores: for a helper with no session, from its previous note on the function to `at`.
fn note_scores(db: &Connection, function: i64, agent: i64, at: f64, inputs: Option<&str>) -> Result<(Option<i64>, Option<i64>), ()> {
    let previous: Option<f64> = db
        .query_row(
            "SELECT MAX(created_at) FROM notes WHERE function_id=? AND agent_id=? AND created_at<?",
            params![function, agent, at],
            |row| Ok(match row.get_ref(0)? {
                ValueRef::Null => Ok(None),
                other => moment(other).map(Some),
            }),
        )
        .map_err(declined)??;
    let start = previous.filter(|p| *p != 0.0).unwrap_or(0.0); // (`previous or 0`)
    let measured = scores(db, function, agent, start, at, inputs)?;
    if inputs.is_none() && measured == (None, None) {
        current_scores(db, function, at)
    } else {
        Ok(measured)
    }
}

/// A database error, or a value the app's Python would meet differently: not ours to answer.
fn declined<E>(_: E) {}

/// An optional time from a column.
fn maybe_moment(value: ValueRef) -> Result<Option<f64>, ()> {
    match value {
        ValueRef::Null => Ok(None),
        other => moment(other).map(Some),
    }
}

/// agent_notes.session_for: the helper's session at `at` in this project: (id, started_at, ended_at).
fn session_for(tx: &Connection, project_id: i64, agent_name: &str, at: f64) -> Result<Option<(i64, f64, Option<f64>)>, ()> {
    let sessions = tx.query_row("SELECT 1 FROM sqlite_master WHERE name='helper_sessions'", [], |_| Ok(())).optional().map_err(declined)?;
    if sessions.is_none() {
        return Ok(None);
    }
    let found = tx
        .query_row(
            "SELECT s.id,s.started_at,s.ended_at FROM helper_sessions s JOIN projects p ON p.slug=s.project \
             WHERE p.id=? AND s.agent=? AND s.started_at<=? AND (s.ended_at IS NULL OR s.ended_at>=?) \
             ORDER BY s.id DESC LIMIT 1",
            params![project_id, agent_name, at, at],
            |row| Ok((integer(row.get_ref(0)?), moment(row.get_ref(1)?), maybe_moment(row.get_ref(2)?))),
        )
        .optional()
        .map_err(declined)?;
    match found {
        None => Ok(None),
        Some((id, started, ended)) => Ok(Some((id?.ok_or(())?, started?, ended?))),
    }
}

/// agent_notes.latest_inputs: the build inputs of the helper's latest scored try in [since, at].
fn latest_inputs(tx: &Connection, function: i64, agent: i64, since: f64, at: f64) -> Result<Option<String>, ()> {
    let found = tx
        .query_row(
            "SELECT handoff_inputs FROM attempts WHERE function_id=? AND agent_id=? AND score IS NOT NULL \
             AND created_at BETWEEN ? AND ? ORDER BY created_at DESC,id DESC LIMIT 1",
            params![function, agent, since, at],
            |row| Ok(match row.get_ref(0)? {
                ValueRef::Null => Ok(None),
                ValueRef::Text(t) => String::from_utf8(t.to_vec()).map(Some).map_err(declined),
                _ => Err(()),
            }),
        )
        .optional()
        .map_err(declined)?;
    found.unwrap_or(Ok(None))
}

/// network.Network.add_note, as tools.py reaches it with a function and no measured scores: the note, appended to the
/// helper's session note for the same inputs or new, and the `note` event. Returns the reply and what the app is told.
#[allow(clippy::too_many_arguments)]
fn note(
    connection: &mut Connection,
    db_path: &Path,
    slug: &str,
    project_id: i64,
    agent_id: i64,
    agent_name: &str,
    function_name: &str,
    text: &str,
) -> Option<(String, Value)> {
    let _gate = crate::deep_records::Gate::hold_within(db_path, GATE).ok()?;
    let tx = connection.transaction_with_behavior(TransactionBehavior::Immediate).ok()?;
    let reply_for = |name: &str| format!("Noted. Other agents will see it when they open {name}.");
    let function: Option<(i64, i64, String)> = tx
        .query_row(
            "SELECT f.id,f.project_id,f.name FROM functions f JOIN projects p ON p.id=f.project_id WHERE p.slug=? AND f.name=?",
            params![slug, function_name],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .optional()
        .ok()?;
    let (function_id, function_project, name) = function?;
    if function_project != project_id || name != function_name {
        return None;
    }
    let told = json!({"kind": "note", "function": name, "function_id": function_id});
    // agent_notes.save: one copy of a finding for a function that isn't matched, whoever repeats it
    let same = tx
        .query_row(
            "SELECT 1 FROM functions f JOIN notes n ON n.function_id=f.id AND n.project_id=f.project_id \
             WHERE f.id=? AND f.project_id=? AND f.status<>'matched' AND n.text=?",
            params![function_id, project_id, text],
            |_| Ok(()),
        )
        .optional()
        .ok()?;
    if same.is_some() {
        return Some((reply_for(&name), told)); // (nothing is saved, and the app says the same)
    }
    let at = now();
    let session = session_for(&tx, project_id, agent_name, at).ok()?;
    let inputs = latest_inputs(&tx, function_id, agent_id, session.map_or(0.0, |s| s.1), at).ok()?;
    let (before, after) = match session {
        // (`session['ended_at'] or time.time()`)
        Some((_, started, ended)) => {
            scores(&tx, function_id, agent_id, started, ended.filter(|e| *e != 0.0).unwrap_or_else(now), inputs.as_deref()).ok()?
        }
        None => note_scores(&tx, function_id, agent_id, at, inputs.as_deref()).ok()?,
    };
    let previous: Option<(i64, String)> = match session {
        Some((session_id, _, _)) => tx
            .query_row(
                "SELECT id,text FROM notes WHERE function_id=? AND agent_id=? AND session_id=? AND handoff_inputs IS ? \
                 ORDER BY id DESC LIMIT 1",
                params![function_id, agent_id, session_id, inputs],
                |row| Ok((row.get::<_, i64>(0)?, row.get::<_, String>(1)?)),
            )
            .optional()
            .ok()?,
        None => None,
    };
    if let Some((id, earlier)) = previous {
        let combined = if earlier.contains(text) { earlier } else { format!("{earlier}\n\n{text}") };
        tx.execute("UPDATE notes SET text=?,score_before=?,score_after=? WHERE id=?", params![combined, before, after, id]).ok()?;
    } else {
        tx.execute(
            "INSERT INTO notes(project_id,function_id,agent_id,text,created_at,session_id,score_before,score_after,handoff_inputs) \
             VALUES(?,?,?,?,?,?,?,?,?)",
            params![project_id, function_id, agent_id, text, at, session.map(|s| s.0), before, after, inputs],
        )
        .ok()?;
    }
    // network.Network._event
    tx.execute(
        "INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
        params![project_id, agent_id, "note", name, now()],
    )
    .ok()?;
    tx.commit().ok()?;
    Some((reply_for(&name), told))
}

// ------------------------------------------------------------------------------------ upvote_repair_example

/// app/repair_search.upvote, once its argument is a valid ID. An example that doesn't exist here is the app's error.
fn vote(connection: &mut Connection, db_path: &Path, project_id: i64, agent_id: i64, id: i64) -> Option<(String, Value)> {
    let _gate = crate::deep_records::Gate::hold_within(db_path, GATE).ok()?;
    let tx = connection.transaction_with_behavior(TransactionBehavior::Immediate).ok()?;
    tx.query_row(
        "SELECT 1 FROM main.repair_examples WHERE id=? AND project_id=? AND status!='dismissed'",
        params![id, project_id],
        |_| Ok(()),
    )
    .optional()
    .ok()??;
    let added = tx.execute("INSERT OR IGNORE INTO repair_example_votes(example_id,agent_id) VALUES(?,?)", params![id, agent_id]).ok()?;
    tx.commit().ok()?;
    let reply = if added > 0 { format!("Upvoted repair example #{id}.") } else { format!("You already upvoted repair example #{id}.") };
    Some((reply, json!({"kind": "vote", "example": id, "added": added > 0})))
}

// ----------------------------------------------------------------------------------------------- the gateway

impl Gateway {
    /// A write tool answered with the database change made here (see the module docs), or None: nothing was written,
    /// and the app answers.
    pub(crate) async fn write_from_here(&self, message: &Value, headers: &HeaderMap, tool: &str) -> Option<Value> {
        let id = message.get("id").cloned().unwrap_or(Value::Null);
        let arguments = message.pointer("/params/arguments").cloned().unwrap_or_else(|| json!({}));
        let auth = bearer(headers);
        if !self.behind_of(&auth).is_empty() {
            return None; // (a call still running in the app, a release left behind: the app answers after it)
        }
        let started = Instant::now();
        let state = Arc::new(AtomicU8::new(PENDING));
        let (writes, held, tool_name, asked) = (self.writes.clone(), state.clone(), tool.to_string(), arguments.clone());
        let mut work = tokio::task::spawn_blocking(move || writes.attempt(&held, &auth, &tool_name, &asked));
        let outcome = match tokio::time::timeout(START, &mut work).await {
            Ok(joined) => joined.ok()?,
            Err(_) => {
                // Not started: cancel it, and the app answers. Started: it ends on its own bounds; its result stands.
                if state.compare_exchange(PENDING, CANCELLED, Ordering::SeqCst, Ordering::SeqCst).is_ok() {
                    return None;
                }
                work.await.ok()?
            }
        };
        let (served, write) = outcome?;
        self.answered.fetch_add(1, Ordering::Relaxed);
        self.report_write(&served, tool, &arguments, started, write);
        Some(json!({"jsonrpc": "2.0", "id": id, "result": {
            "content": [{"type": "text", "text": served.text}],
            "structuredContent": {"result": served.text},
            "isError": false}}))
    }

    /// `Gateway::report`, with what the app has to do for the write (app/gateway_writes.py).
    fn report_write(&self, served: &Served, tool: &str, arguments: &Value, started: Instant, write: Value) {
        use std::io::Write;
        let call_id = format!("gw{:x}{:x}", std::process::id(), self.reports.fetch_add(1, Ordering::Relaxed));
        let report = json!({"call": {
            "agent_id": served.agent_id, "agent_name": served.agent_name, "slug": served.slug, "name": tool,
            "arguments": arguments, "call_id": call_id, "content": served.text, "write": write,
            "timings": {"dispatch_ms": (started.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0, "gateway": true},
        }});
        let mut out = std::io::stdout().lock();
        let _ = writeln!(out, "{report}");
        let _ = out.flush();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn python_strips_what_rust_does_not() {
        assert_eq!(py_strip(" \u{1f}\tnote \u{a0}\n"), "note");
        assert_eq!(py_strip("\u{200b}x"), "\u{200b}x"); // (a zero-width space is not whitespace in either)
        assert_eq!(py_strip("é "), "é");
    }

    #[test]
    fn a_plain_note_is_planned_and_the_app_s_own_cases_are_not() {
        let plan = |value: Value| Plan::note(&value);
        assert!(matches!(plan(json!({"text": "  x y ", "function": "f"})), Some(Plan::Note { text, .. }) if text == "x y"));
        assert!(plan(json!({"text": "   ", "function": "f"})).is_none());
        assert!(plan(json!({"text": "x", "function": ""})).is_none());
        assert!(plan(json!({"text": "x", "function": " f"})).is_none());
        assert!(plan(json!({"text": "x"})).is_none());
        assert!(plan(json!({"text": "x", "function": "f", "project": "p"})).is_none());
        assert!(plan(json!({"text": 3, "function": "f"})).is_none());
        assert!(plan(json!({"text": "Deep permuter: x", "function": "f"})).is_none());
        assert!(plan(json!({"text": "Deep permutation turn ended; improvements shared.", "function": "f"})).is_none());
        let long = "é".repeat(NOTE_CHARS + 10);
        let Some(Plan::Note { text, .. }) = plan(json!({"text": long, "function": "f"})) else { panic!() };
        assert_eq!(text.chars().count(), NOTE_CHARS);
    }

    #[test]
    fn a_vote_needs_exactly_one_integer_id() {
        let plan = |value: Value| Plan::vote(&value).map(|p| matches!(p, Plan::Vote { .. }));
        assert_eq!(plan(json!({"id": 7})), Some(true));
        assert_eq!(plan(json!({"id": 0})), None);
        assert_eq!(plan(json!({"id": -1})), None);
        assert_eq!(plan(json!({"id": 7.0})), None);
        assert_eq!(plan(json!({"id": "7"})), None);
        assert_eq!(plan(json!({"id": 7, "x": 1})), None);
        assert_eq!(plan(json!({"id": u64::MAX})), None);
    }
}
