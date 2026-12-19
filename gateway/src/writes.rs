//! Simple write tools the gateway answers itself: `add_note`, `upvote_repair_example`, `report_candidate_issue`, and `release_function` for a function the helper no longer holds.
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
use sha2::{Digest, Sha256};

use crate::native::{lease_token, Continuing, Held, Native, Routes, Served, PREPARED_KEEP};
use crate::{bearer, Gateway};

pub const TOOLS: [&str; 5] = ["add_note", "upvote_repair_example", "report_candidate_issue", "release_function", "release_and_continue"];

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

    /// A compile_and_diff miss answered here (compiles.rs). Blocking.
    pub fn compile(&self, state: &AtomicU8, auth: &str, arguments: &Value) -> Option<(Served, Value)> {
        crate::compiles::attempt(&self.native, &|path| self.connection(path), state, auth, arguments)
            .map_err(crate::compiles::declined)
            .ok()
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

    /// Whether the app still owes this helper the side effects of a release the gateway made for it (a record of
    /// `gateway-release:<agent>:` in its project's settings): its calls are the app's until it has applied them, as the
    /// app's own release finished them before the helper's next call. Blocking.
    pub fn pending(&self, auth: &str) -> bool {
        // (project_info: a tool every helper has; release_function is hidden from automatically assigned ones)
        let Some((routes, agent_id, _, slug)) = self.native.helper(auth, "project_info") else { return false };
        let Some(project) = routes.projects.get(&slug) else { return false };
        let Some(connection) = self.connection(&project.db) else { return true };
        let connection = connection.lock().unwrap();
        connection
            .query_row(
                "SELECT 1 FROM settings WHERE key>=? AND key<? LIMIT 1",
                params![format!("gateway-release:{agent_id}:"), format!("gateway-release:{agent_id};")],
                |_| Ok(()),
            )
            .optional()
            .map_or(true, |found| found.is_some())
    }

    /// The answer, and what the app has to do for it, or None: nothing was written. Blocking.
    fn attempt(&self, state: &AtomicU8, auth: &str, tool: &str, arguments: &Value, alone: bool) -> Option<(Served, Value)> {
        let (routes, agent_id, agent_name, slug) = self.native.helper(auth, tool)?;
        let project = routes.projects.get(&slug)?;
        // release_and_continue: an automatically assigned helper's release and its next assignment (`held`), for the
        // helpers the app publishes as `continuing`; ROM projects only.
        let continuing = if tool == "release_and_continue" {
            if project.fork {
                return None;
            }
            Some(routes.continuing.get(&agent_id)?.clone())
        } else {
            if !routes.writers.contains(&agent_id) {
                return None;
            }
            // A fork's release of a held claim is answered too (`held` declines what only the app can match); its other
            // release_function cases and every other tool of a fork stay with `serves`.
            if !project.serves(tool) && !(tool == "release_function" && project.fork && project.fork_root.is_some()) {
                return None;
            }
            None
        };
        let plan = match tool {
            "add_note" => Plan::note(arguments)?,
            "upvote_repair_example" => Plan::vote(arguments)?,
            "report_candidate_issue" => Plan::issue(arguments)?,
            "release_function" | "release_and_continue" => Plan::release(arguments)?,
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
            Plan::Issue(ask) => issue(&mut connection, db, &slug, project.id, agent_id, &agent_name, &ask)?,
            Plan::Release(ask) => release(&mut connection, db, &slug, project.id, project.fork, agent_id, &agent_name, &ask, &routes, alone, continuing.as_ref())?,
        };
        Some((Served { text, agent_id, agent_name, slug }, write))
    }
}

enum Plan {
    Note { text: String, function: String },
    Vote { id: i64 },
    Issue(Issue),
    Release(Release),
}

/// release_function's arguments for the one case the gateway answers: a release of a function the helper no longer
/// holds (see `release`). Everything is as the helper sent it, the digests of the app's receipts are over it.
struct Release {
    function: String,
    notes: String,
    needs: String,
    not_c: bool,
    move_on: bool,
    claim_token: String,
}

/// report_candidate_issue's arguments, already checked against the app's own rules for them.
struct Issue {
    function: String,
    revision: String,
    issue: String,
    reason: String,
    alternative: String,
}

/// candidate_quality.ISSUES
const ISSUES: [&str; 5] = ["uninitialized", "loop_mutation", "wrong_store", "wrong_value", "other"];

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

    /// candidate_quality.report up to its reads: strings, a supported issue, a reason of 10-600 characters, revisions
    /// of 20 or 64 lowercase hex digits. What the app refuses it says itself.
    fn issue(arguments: &Value) -> Option<Plan> {
        let object = arguments.as_object()?;
        let known = ["function", "revision", "issue", "reason", "alternative_revision"];
        if !object.keys().all(|k| known.contains(&k.as_str())) {
            return None;
        }
        let text = |key: &str| object.get(key)?.as_str().map(str::to_string);
        let function = text("function")?;
        let (revision, issue, reason) = (text("revision")?, text("issue")?, text("reason")?);
        let alternative = if object.contains_key("alternative_revision") { text("alternative_revision")? } else { String::new() };
        let reason = py_strip(&reason).to_string();
        let hex = |value: &str| value.is_empty() || ((value.len() == 20 || value.len() == 64) && value.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)));
        if function.is_empty() || function != function.trim() || revision.is_empty() || !ISSUES.contains(&issue.as_str())
            || !(10..=600).contains(&reason.chars().count()) || !hex(&revision) || !hex(&alternative) || reason.contains('\0')
        {
            return None;
        }
        Some(Plan::Issue(Issue { function, revision, issue, reason, alternative }))
    }

    /// tools._release_with_experiment and engine release_function up to the claim check: strings and booleans only, no
    /// verdict (`not_c`), no prerequisite (`needs`), no `start_from`, no `next_experiment`; findings the app would
    /// refuse or treat as bookkeeping are the app's.
    fn release(arguments: &Value) -> Option<Plan> {
        let object = arguments.as_object()?;
        let known = ["function", "notes", "needs", "not_c", "move_on", "next_experiment", "claim_token", "start_from"];
        if !object.keys().all(|k| known.contains(&k.as_str())) {
            return None;
        }
        let text = |key: &str| match object.get(key) {
            None => Some(String::new()),
            Some(Value::String(s)) => Some(s.clone()),
            _ => None,
        };
        let flag = |key: &str| match object.get(key) {
            None => Some(false),
            Some(Value::Bool(b)) => Some(*b),
            _ => None,
        };
        let function = object.get("function")?.as_str()?.to_string();
        let (notes, needs, claim_token, start_from) = (text("notes")?, text("needs")?, text("claim_token")?, text("start_from")?);
        let (not_c, move_on) = (flag("not_c")?, flag("move_on")?);
        if !matches!(object.get("next_experiment"), None | Some(Value::Null)) || !start_from.is_empty() || not_c {
            return None;
        }
        if !py_strip(&needs).is_empty() {
            return None; // (a prerequisite is recorded and may pivot: the app's)
        }
        let stripped = py_strip(&notes);
        if function.is_empty() || function != function.trim() || [&function, &notes, &needs, &claim_token].iter().any(|t| t.contains('\0')) {
            return None;
        }
        // (the same notes the app leaves to itself in add_note; with move_on, notes it wants are its to ask for)
        if (move_on && stripped.is_empty())
            || notes.starts_with("Deep permuter:")
            || stripped.contains("Deep permutation turn ended")
            || stripped.contains("Released because its agent stopped")
            || stripped.contains("max tries reached")
        {
            return None;
        }
        Some(Plan::Release(Release { function, notes, needs, not_c, move_on, claim_token }))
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
    let done = note_in(&tx, slug, project_id, agent_id, agent_name, function_name, text)?;
    tx.commit().ok()?;
    Some(done)
}

/// `note` inside the caller's transaction (release_function's findings are saved in the one it writes its receipts in).
fn note_in(
    tx: &Connection,
    slug: &str,
    project_id: i64,
    agent_id: i64,
    agent_name: &str,
    function_name: &str,
    text: &str,
) -> Option<(String, Value)> {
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
    let session = session_for(tx, project_id, agent_name, at).ok()?;
    let inputs = latest_inputs(tx, function_id, agent_id, session.map_or(0.0, |s| s.1), at).ok()?;
    let (before, after) = match session {
        // (`session['ended_at'] or time.time()`)
        Some((_, started, ended)) => {
            scores(tx, function_id, agent_id, started, ended.filter(|e| *e != 0.0).unwrap_or_else(now), inputs.as_deref()).ok()?
        }
        None => note_scores(tx, function_id, agent_id, at, inputs.as_deref()).ok()?,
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

// ------------------------------------------------------------------------------- report_candidate_issue

/// Python's `json.dumps` of a string (ASCII only: everything else as \\uXXXX, astral characters as surrogate pairs).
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

/// The elements of a JSON array as the text they were written in, when the array is exactly what `json.dumps` writes
/// ("[a, b]"): the app writes every value of this key that way, and a record it keeps is written back as it was.
fn split_array(text: &str) -> Option<Vec<&str>> {
    let inner = text.strip_prefix('[')?.strip_suffix(']')?;
    if inner.is_empty() {
        return Some(vec![]);
    }
    let (mut parts, mut start, mut depth, mut quoted, mut escaped) = (vec![], 0usize, 0i32, false, false);
    let bytes = inner.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        let b = bytes[i];
        if quoted {
            if escaped {
                escaped = false;
            } else if b == b'\\' {
                escaped = true;
            } else if b == b'"' {
                quoted = false;
            }
        } else {
            match b {
                b'"' => quoted = true,
                b'{' | b'[' => depth += 1,
                b'}' | b']' => depth -= 1,
                b',' if depth == 0 => {
                    parts.push(&inner[start..i]);
                    if bytes.get(i + 1) != Some(&b' ') {
                        return None;
                    }
                    start = i + 2;
                    i += 1;
                }
                _ => {}
            }
        }
        i += 1;
    }
    if quoted || depth != 0 {
        return None;
    }
    parts.push(&inner[start..]);
    Some(parts)
}

/// Whether `text` is written exactly as `json.dumps` writes a value: no whitespace but one space after each `,` and `:`,
/// strings in ASCII with lowercase `\\uXXXX` escapes, numbers that are plain integers (so re-dumping it can't change it).
fn dumped_by_python(text: &str) -> bool {
    let bytes = text.as_bytes();
    let (mut i, mut quoted) = (0, false);
    while i < bytes.len() {
        let b = bytes[i];
        if quoted {
            match b {
                b'"' => quoted = false,
                b'\\' => {
                    match bytes.get(i + 1) {
                        Some(b'"' | b'\\' | b'n' | b'r' | b't' | b'b' | b'f') => i += 1,
                        Some(b'u') => {
                            let digits = bytes.get(i + 2..i + 6);
                            if !digits.is_some_and(|d| d.iter().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(c))) {
                                return false;
                            }
                            // (Python writes \u escapes only for what it must: controls, DEL and non-ASCII)
                            let code = u32::from_str_radix(std::str::from_utf8(digits.unwrap()).unwrap_or("0"), 16).unwrap_or(0);
                            if (0x20..0x7f).contains(&code) {
                                return false;
                            }
                            i += 5;
                        }
                        _ => return false,
                    }
                }
                b' '..=b'~' => {}
                _ => return false, // raw control or non-ASCII
            }
        } else {
            match b {
                b'"' => quoted = true,
                b',' | b':' => {
                    if bytes.get(i + 1) != Some(&b' ') {
                        return false;
                    }
                    i += 1;
                }
                b' ' | b'\t' | b'\n' | b'\r' => return false,
                // numbers with a point or an exponent (floats) are not copied
                b'.' | b'+' | b'E' => return false,
                b'e' if i > 0 && bytes[i - 1].is_ascii_digit() => return false,
                _ => {}
            }
        }
        i += 1;
    }
    !quoted
}

/// The SHA-256 (hex) of an attempt's or a function's source column: the text itself, or the digest the app keeps a
/// packed text under (its SHA-256, checked to have its payload).
fn source_digest(db: &Connection, text: ValueRef, hash: ValueRef) -> Option<String> {
    match hash {
        ValueRef::Text(h) => {
            let h = std::str::from_utf8(h).ok()?;
            if h.len() != 64 || !h.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
                return None;
            }
            let there = db.query_row("SELECT 1 FROM text_payloads WHERE hash=?", [h], |_| Ok(())).optional().ok()?;
            there.map(|_| h.to_string())
        }
        ValueRef::Null => match text {
            ValueRef::Text(t) => Some(hex_of(&Sha256::digest(t))),
            _ => None,
        },
        _ => None,
    }
}

fn hex_of(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// candidate_quality.report: the concern recorded under the candidate's source hash, in the function's
/// `candidate-quality:` setting (the newest four records), and the `investigation` event the dispatcher adds after it.
#[allow(clippy::too_many_arguments)]
fn issue(
    connection: &mut Connection,
    db_path: &Path,
    slug: &str,
    project_id: i64,
    agent_id: i64,
    agent_name: &str,
    ask: &Issue,
) -> Option<(String, Value)> {
    let _gate = crate::deep_records::Gate::hold_within(db_path, GATE).ok()?;
    let tx = connection.transaction_with_behavior(TransactionBehavior::Immediate).ok()?;
    let found = tx
        .query_row(
            "SELECT f.id,f.project_id,f.name,f.status,f.best_source FROM functions f JOIN projects p ON p.id=f.project_id \
             WHERE p.slug=? AND f.name=?",
            params![slug, ask.function],
            |row| {
                let (bytes, packed) = match row.get_ref(4)? {
                    ValueRef::Null => (Some(None), false),
                    ValueRef::Text(t) => (Some(Some(t.to_vec())), false),
                    ValueRef::Blob(b) => (Some(Some(b.to_vec())), true),
                    _ => (None, false),
                };
                Ok((row.get::<_, i64>(0)?, row.get::<_, i64>(1)?, row.get::<_, String>(2)?, row.get::<_, String>(3)?, bytes, packed))
            },
        )
        .optional()
        .ok()?;
    let (function_id, function_project, name, status, best, packed) = found?;
    if function_project != project_id || name != ask.function || status != "open" {
        return None;
    }
    let best = best?;
    // (fn['best_source'] or ''): the text, or the packed text's SHA-256 it is stored under
    let (best_digest, best_present) = match best {
        None => (hex_of(&Sha256::digest(b"")), false),
        Some(bytes) if packed && bytes.len() == 32 => (hex_of(&bytes), true),
        Some(_) if packed => return None,
        Some(bytes) => (hex_of(&Sha256::digest(&bytes)), !bytes.is_empty()),
    };
    // (the app asks for the helper's claim on it, expired or not)
    tx.query_row("SELECT 1 FROM claims WHERE function_id=? AND agent_id=?", params![function_id, agent_id], |_| Ok(())).optional().ok()??;
    let rows: Vec<(String, bool)> = {
        let mut statement = tx
            .prepare(
                "SELECT source,source_hash,compiled,score FROM attempts WHERE function_id=? AND (source_hash IS NOT NULL OR source IS NOT NULL) \
                 ORDER BY id DESC LIMIT 1000",
            )
            .ok()?;
        let mut query = statement.query(params![function_id]).ok()?;
        let mut rows = vec![];
        while let Some(row) = query.next().ok()? {
            let ok = match (row.get_ref(2).ok()?, row.get_ref(3).ok()?) {
                (ValueRef::Integer(c), score) => c != 0 && !matches!(score, ValueRef::Null),
                (ValueRef::Null, _) => false,
                _ => return None,
            };
            let digest = source_digest(&tx, row.get_ref(0).ok()?, row.get_ref(1).ok()?).unwrap_or_default();
            rows.push((digest, ok)); // (an empty digest never matches: the app's own error for such a row is not reproduced)
        }
        rows
    };
    // the attempts' ids, for the linked alternative
    let ids: Vec<i64> = {
        let mut statement = tx
            .prepare("SELECT id FROM attempts WHERE function_id=? AND (source_hash IS NOT NULL OR source IS NOT NULL) ORDER BY id DESC LIMIT 1000")
            .ok()?;
        let found = statement.query_map(params![function_id], |row| row.get::<_, i64>(0)).ok()?.collect::<Result<_, _>>().ok()?;
        found
    };
    if rows.iter().any(|(digest, _)| digest.is_empty()) {
        return None; // (a packed text without its payload, a source of an odd type: the app's error)
    }
    let find = |value: &str, compiled: bool| rows.iter().position(|(digest, ok)| digest.starts_with(value) && (!compiled || *ok));
    let bad = find(&ask.revision, false);
    if bad.is_none() && !(best_present && best_digest.starts_with(&ask.revision)) {
        return None;
    }
    let digest = bad.map_or_else(|| best_digest.clone(), |at| rows[at].0.clone());
    let alternative = if ask.alternative.is_empty() { None } else { find(&ask.alternative, true) };
    if !ask.alternative.is_empty() && alternative.map_or(true, |at| rows[at].0 == digest) {
        return None;
    }
    let key = format!("candidate-quality:{function_id}");
    let stored: Option<String> = tx
        .query_row("SELECT value FROM settings WHERE key=?", [&key], |row| match row.get_ref(0)? {
            ValueRef::Text(t) => Ok(String::from_utf8(t.to_vec()).ok()),
            _ => Ok(None),
        })
        .optional()
        .ok()?
        .map(|v| v.ok_or(()))
        .transpose()
        .ok()?;
    let kept_text = stored.unwrap_or_else(|| "[]".to_string());
    let elements = split_array(&kept_text)?;
    let mut previous: Option<Value> = None;
    let mut others: Vec<&str> = vec![];
    for element in &elements {
        let record: Value = serde_json::from_str(element).ok()?;
        let hash = record.as_object()?.get("source_hash")?.as_str()?;
        if hash == digest {
            if previous.is_none() {
                previous = Some(record);
            }
        } else {
            if !dumped_by_python(element) {
                return None;
            }
            others.push(element);
        }
    }
    // (every record of the same hash goes: `saved = [r for r in saved if r['source_hash'] != digest]`)
    let empty = Value::Null;
    let before = previous.as_ref().unwrap_or(&empty);
    let mut linked: Vec<i64> = vec![];
    if let Some(at) = alternative {
        linked.push(ids[at]);
    }
    match before.get("alternatives") {
        None => {}
        Some(Value::Array(items)) => {
            for item in items {
                if !(item.is_i64() || item.is_u64()) {
                    return None;
                }
                let id = item.as_i64()?;
                if !linked.contains(&id) {
                    linked.push(id);
                }
            }
        }
        _ => return None,
    }
    linked.truncate(3);
    let review = match before.get("review") {
        None => "pending".to_string(),
        Some(Value::String(s)) => s.clone(),
        _ => return None,
    };
    let corrected = match alternative {
        Some(at) => ids[at].to_string(),
        None => match before.get("corrected_attempt") {
            None | Some(Value::Null) => "null".to_string(),
            Some(value) if value.is_i64() || value.is_u64() => value.as_i64()?.to_string(),
            _ => return None,
        },
    };
    let item = format!(
        "{{\"source_hash\": {}, \"issue\": {}, \"warning\": {}, \"agent\": {}, \"alternatives\": [{}], \"review\": {}, \"structured\": true, \"corrected_attempt\": {}}}",
        py_json_string(&digest),
        py_json_string(&ask.issue),
        py_json_string(&ask.reason),
        py_json_string(agent_name),
        linked.iter().map(i64::to_string).collect::<Vec<_>>().join(", "),
        py_json_string(&review),
        corrected
    );
    let mut all: Vec<String> = others.iter().map(|s| s.to_string()).collect();
    all.push(item);
    let tail = &all[all.len().saturating_sub(4)..];
    let value = format!("[{}]", tail.join(", "));
    tx.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", params![key, value]).ok()?;
    // candidate_quality's dispatcher: session_followups.investigation_completed
    tx.execute(
        "INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
        params![project_id, agent_id, "investigation", "report_candidate_issue", now()],
    )
    .ok()?;
    tx.commit().ok()?;
    let reply = format!(
        "Candidate issue recorded as a hypothesis, tied to revision {}. Best C, score and exact-match status unchanged. Release with notes when finished; agents and automatic repairs can continue while this concern is reviewed.",
        &digest[..20]
    );
    Some((reply, json!({"kind": "issue", "function": name, "function_id": function_id})))
}

// ------------------------------------------------------------------------------------------- release_function

/// One of the app's release receipts (release_receipts.py): the element as written, and what it says.
struct Receipt {
    text: String,
    claim: String,
    request: String,
    reply: String,
}

/// `release-receipts:<agent>:<function>:<kind>`: the (at most two) receipts of that kind, when the value is exactly what
/// the app writes. Absent: none.
fn receipts(tx: &Connection, key: &str) -> Option<Vec<Receipt>> {
    let stored: Option<String> = tx
        .query_row("SELECT value FROM settings WHERE key=?", [key], |row| match row.get_ref(0)? {
            ValueRef::Text(t) => Ok(String::from_utf8(t.to_vec()).ok()),
            _ => Ok(None),
        })
        .optional()
        .ok()?
        .map(|v| v.ok_or(()))
        .transpose()
        .ok()?;
    let text = stored.unwrap_or_else(|| "[]".to_string());
    let mut found = vec![];
    for element in split_array(&text)? {
        let value: Value = serde_json::from_str(element).ok()?;
        let object = value.as_object()?;
        if object.len() != 3 || !dumped_by_python(element) {
            return None;
        }
        let field = |name: &str| object.get(name)?.as_str().map(str::to_string);
        found.push(Receipt { text: element.to_string(), claim: field("claim")?, request: field("request")?, reply: field("reply")? });
    }
    // (the app keeps the last two; json.dumps of those is what it reads back)
    (found.len() <= 2).then_some(found)
}

/// The digest release_receipts.operation makes of a request: SHA-256 of `json.dumps(payload, sort_keys=True)`.
fn request_digest(next_experiment: bool, ask: &Release) -> String {
    let flag = |b: bool| if b { "true" } else { "false" };
    let experiment = if next_experiment { "\"next_experiment\": null, " } else { "" };
    let payload = format!(
        "{{\"move_on\": {}, \"needs\": {}, {}\"not_c\": {}, \"notes\": {}}}",
        flag(ask.move_on),
        py_json_string(&ask.needs),
        experiment,
        flag(ask.not_c),
        py_json_string(&ask.notes)
    );
    hex_of(&Sha256::digest(payload.as_bytes()))
}

/// What the app's receipts do once a release has answered with no claim held on either side of it: the new receipt
/// replaces any of the same request and the last two stay.
fn saved_receipts(kept: &[Receipt], claim: &str, request: &str, reply: &str) -> Option<String> {
    let mut all: Vec<String> = kept.iter().filter(|r| !(r.claim == claim && r.request == request)).map(|r| r.text.clone()).collect();
    all.push(format!("{{\"claim\": {}, \"request\": {}, \"reply\": {}}}", py_json_string(claim), py_json_string(request), py_json_string(reply)));
    Some(format!("[{}]", all[all.len().saturating_sub(2)..].join(", ")))
}

/// tools._release_with_experiment and the engine's release_function when the helper holds no claim on the function
/// (a retry, a claim that lapsed or was given up another way): the receipts' replay of an earlier answer, or "already
/// released", with the findings noted. A function the helper holds is released by the app: its claim row, the
/// session's budget, the push-back rules, the hand-off clock, the stall and quality records and the repair job it
/// queues, whose id is in the reply, are the app's.
fn release(
    connection: &mut Connection,
    db_path: &Path,
    slug: &str,
    project_id: i64,
    fork: bool,
    agent_id: i64,
    agent_name: &str,
    ask: &Release,
    routes: &Routes,
    alone: bool,
    continuing: Option<&Continuing>,
) -> Option<(String, Value)> {
    let _gate = crate::deep_records::Gate::hold_within(db_path, GATE).ok()?;
    let tx = connection.transaction_with_behavior(TransactionBehavior::Immediate).ok()?;
    let function: Option<(i64, i64, String)> = tx
        .query_row(
            "SELECT f.id,f.project_id,f.name FROM functions f JOIN projects p ON p.id=f.project_id WHERE p.slug=? AND f.name=?",
            params![slug, ask.function],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .optional()
        .ok()?;
    let (function_id, function_project, name) = function?;
    if function_project != project_id || name != ask.function {
        return None;
    }
    // a claim of the helper's on it, expired or not: a release with side effects (`held`)
    let claimed: Option<Option<f64>> = tx
        .query_row("SELECT claimed_at FROM claims WHERE function_id=? AND agent_id=?", params![function_id, agent_id], |row| {
            Ok(match row.get_ref(0)? {
                ValueRef::Integer(i) => Some(i as f64),
                ValueRef::Real(f) => Some(f),
                _ => None,
            })
        })
        .optional()
        .ok()?;
    if let Some(claimed_at) = claimed {
        return held(tx, slug, project_id, fork, agent_id, agent_name, &name, function_id, claimed_at?, ask, routes, alone, continuing);
    }
    // (a fork's release with no claim runs the fork engine's own steps: the app answers)
    if fork {
        return None;
    }
    let told = |saved: bool| json!({"kind": "release", "function": name, "function_id": function_id, "saved": saved});
    // the outer receipts (the tool's): an earlier answer to the same request is repeated as it was
    let tool_key = format!("release-receipts:{agent_id}:{function_id}:tool");
    let function_key = format!("release-receipts:{agent_id}:{function_id}:function");
    let tool_receipts = receipts(&tx, &tool_key)?;
    let tool_request = request_digest(true, ask);
    let earlier = tool_receipts
        .iter()
        .rev()
        .find(|r| r.request == tool_request && (ask.claim_token.is_empty() || ask.claim_token == r.claim));
    if let Some(earlier) = earlier {
        return Some((earlier.reply.clone(), told(false)));
    }
    if !ask.claim_token.is_empty() {
        return None; // ("The release claim_token is stale": the app's error)
    }
    // the engine's own receipts: an earlier raw answer would pass through the tool's reply handling: the app's
    let function_receipts = receipts(&tx, &function_key)?;
    let function_request = request_digest(false, ask);
    if function_receipts.iter().any(|r| r.request == function_request) {
        return None;
    }
    let findings = py_strip(&ask.notes);
    let mut saved = false;
    if !findings.is_empty() {
        let text: String = findings.chars().take(NOTE_CHARS).collect();
        note_in(&tx, slug, project_id, agent_id, agent_name, &name, &text)?;
        saved = true;
    }
    let reply = format!("{name} is already released from your claims. {}Claim another eligible function.", if saved { "Findings saved. " } else { "" });
    if reply.chars().count() > 4096 {
        return None; // (the app cuts what it keeps)
    }
    for (key, kept, request) in [(&function_key, &function_receipts, &function_request), (&tool_key, &tool_receipts, &tool_request)] {
        let value = saved_receipts(kept, "", request, &reply)?;
        tx.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", params![key, value]).ok()?;
    }
    tx.commit().ok()?;
    Some((reply, told(true)))
}

/// engine `_rom_release_exempt`: an open boundary report for the function in the project's config. An error is "not exempt".
fn boundary_waits(db: &Connection, project_id: i64, name: &str) -> Option<bool> {
    let config: String = db.query_row("SELECT config FROM projects WHERE id=?", [project_id], |row| row.get(0)).ok()?;
    let config: Value = serde_json::from_str(&config).ok()?;
    let reports = match config.get("boundaries") {
        None => return Some(false),
        Some(Value::Array(reports)) => reports,
        _ => return None,
    };
    Some(reports.iter().any(|r| r.get("status").and_then(Value::as_str) == Some("open") && r.get("function").and_then(Value::as_str) == Some(name)))
}

/// The text the engine's reply says of the repair job it queues, without the job's id (which only the app's queue has).
const HANDOFF: &str = "\nCPU handoff queued: bounded repair trials on the saved C, no AI tokens. Further proposals remain for the deep pass.";

/// The digest of a request to Network.release (kind `release`): its notes after the engine's changes, and `not_c`.
fn release_digest(notes: &str) -> String {
    hex_of(&Sha256::digest(format!("{{\"not_c\": false, \"notes\": {}}}", py_json_string(notes)).as_bytes()))
}

/// engine release_function and Network.release for a function the helper holds, which `routes.releases` says passes the
/// push-back (or `move_on`): the claim row, the abandon count, the findings, the `note` and `release` events and the three
/// receipts, in this transaction, and the app's part (stall record, quality capture, review observation, range check,
/// repair job) as a record in the same transaction that the app applies once (app/gateway_writes.py apply). Everything
/// the app judged is read again here and declines when it moved.
#[allow(clippy::too_many_arguments)]
fn held(
    tx: rusqlite::Transaction,
    slug: &str,
    project_id: i64,
    fork: bool,
    agent_id: i64,
    agent_name: &str,
    name: &str,
    function_id: i64,
    claimed_at: f64,
    ask: &Release,
    routes: &Routes,
    alone: bool,
    continuing: Option<&Continuing>,
) -> Option<(String, Value)> {
    let entry: &Held = routes.releases.get(&(agent_id, function_id))?;
    // (the helper's other calls running in the app may be compiling this function: the app releases then, in order)
    // (the route's float went through JSON, which may be an ulp off: a new claim is seconds apart, not microseconds)
    if !alone || !(ask.move_on || entry.ready) || (entry.claimed_at - claimed_at).abs() > 1e-6 {
        return None;
    }
    let (status, best, insns, abandons, has_source) = tx
        .query_row("SELECT status,best_score,n_insns,abandons,best_source FROM functions WHERE id=?", [function_id], |row| {
            let number = |i: usize| -> rusqlite::Result<Option<Option<i64>>> {
                Ok(match row.get_ref(i)? {
                    ValueRef::Null => Some(None),
                    ValueRef::Integer(n) => Some(Some(n)),
                    _ => None,
                })
            };
            let source = match row.get_ref(4)? {
                ValueRef::Null => Some(false),
                ValueRef::Text(t) => Some(!t.is_empty()),
                ValueRef::Blob(b) => Some(!b.is_empty()),
                _ => None,
            };
            Ok((row.get::<_, String>(0)?, number(1)?, number(2)?, row.get::<_, i64>(3)?, source))
        })
        .ok()?;
    let (best, insns, has_source) = (best?, insns?, has_source?);
    if status != "open" || best != entry.best || insns != entry.insns || abandons != entry.abandons {
        return None;
    }
    let (count, last): (i64, Option<i64>) = tx
        .query_row(
            "SELECT COUNT(*),MAX(id) FROM attempts WHERE function_id=? AND agent_id=? AND created_at>=?",
            params![function_id, agent_id, claimed_at],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .ok()?;
    if count != entry.compiles || last != entry.last {
        return None;
    }
    if fork && has_source {
        // ForkEngine.release leaves the file at its best state first when the helper's latest attempt scored worse than
        // the best (a file and judge action of the app's): that release is the app's.
        let latest: Option<Option<i64>> = tx
            .query_row(
                "SELECT score FROM attempts WHERE function_id=? AND agent_id=? ORDER BY id DESC LIMIT 1",
                params![function_id, agent_id],
                |row| {
                    Ok(match row.get_ref(0)? {
                        ValueRef::Null => Some(None),
                        ValueRef::Integer(n) => Some(Some(n)),
                        _ => None,
                    })
                },
            )
            .optional()
            .ok()?
            .unwrap_or(Some(None));
        if let (Some(latest), Some(best)) = (latest?, best) {
            if latest > best {
                return None;
            }
        }
    }
    let token = lease_token(&tx, function_id, project_id, name, agent_id)?;
    if token.is_empty() || (!ask.claim_token.is_empty() && ask.claim_token != token) {
        return None;
    }
    // ready only because compiling can't help (engine `_rom_release_exempt`): the report must still be open
    // (a fork's exemption comes from its build and twins, which the route's word stands for: see `fork`)
    if !fork && !ask.move_on && entry.exempt && !boundary_waits(&tx, project_id, name)? {
        return None;
    }
    let findings = py_strip(&ask.notes);
    let notes = if !findings.is_empty() && entry.compiles == 0 {
        format!("[Released without compiling it once; notes not checked by a compile.] {}", ask.notes)
    } else {
        ask.notes.clone()
    };
    let saved_notes = py_strip(&notes);
    // the three receipts: none of the same request, and (without a token) none at all, as release_receipts.operation
    let tool_key = format!("release-receipts:{agent_id}:{function_id}:tool");
    let function_key = format!("release-receipts:{agent_id}:{function_id}:function");
    let release_key = format!("release-receipts:{agent_id}:{function_id}:release");
    let requests = [
        (&tool_key, request_digest(true, ask)),
        (&function_key, request_digest(false, ask)),
        (&release_key, release_digest(&notes)),
    ];
    let mut kept = vec![];
    for (key, request) in &requests {
        let list = receipts(&tx, key)?;
        if (ask.claim_token.is_empty() && !list.is_empty())
            || list.iter().any(|r| r.request == *request && (ask.claim_token.is_empty() || ask.claim_token == r.claim))
        {
            return None;
        }
        kept.push(list);
    }
    // the reply, as the engine builds it
    let said = format!(
        "Released {name}. Your best attempt is kept.{} Call claim_function for a new one.",
        if saved_notes.is_empty() { "" } else { " Your findings are saved for the next agent." }
    );
    let queued = entry.compiles > 0 && has_source && best.is_some_and(|b| b != 0);
    let reply = format!(
        "{said}{}{}",
        if queued { HANDOFF } else { "" },
        if continuing.is_some() {
            "" // (automatic_pivot: "the assignment response says what comes after this release")
        } else if entry.compiles == 0 {
            "\nYou didn't compile it, so this release doesn't count against your session's claims: claim another one."
        } else {
            "\nClaim the next function now, until you've done your session's full count of claims: the functions left are the hard ones, and that's no reason to stop early."
        }
    );
    if said.chars().count() > 4096 || reply.chars().count() > 4096 {
        return None; // (the app cuts what it keeps)
    }
    // Network.release
    tx.execute("DELETE FROM claims WHERE function_id=?", [function_id]).ok()?;
    tx.execute("UPDATE functions SET abandons=abandons+1 WHERE id=?", [function_id]).ok()?;
    if !saved_notes.is_empty() {
        note_in(&tx, slug, project_id, agent_id, agent_name, name, saved_notes)?;
    }
    tx.execute(
        "INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
        params![project_id, agent_id, "release", name, now()],
    )
    .ok()?;
    // release_and_continue: automatic_assignment.after_tool's next assignment, claimed here as Network.claim_row claims
    // (the claim row, its event, a wait that is over) with the receipt the app prepared and the claim's own token
    let assigned = match continuing {
        Some(continuing) => Some(assign(&tx, slug, project_id, agent_id, function_id, continuing)?),
        None => None,
    };
    // (the receipts of the claim that ended)
    for (((key, request), list), text) in requests.iter().zip(&kept).zip([&reply, &reply, &said]) {
        let value = saved_receipts(list, &token, request, text)?;
        tx.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", params![key, value]).ok()?;
    }
    let effect = format!("gateway-release:{agent_id}:{function_id}:{token}");
    let mut record = json!({
        "function": name, "function_id": function_id, "agent_id": agent_id, "agent_name": agent_name, "slug": slug,
        "notes": notes, "claimed_at": claimed_at, "compiles": entry.compiles, "no_better": entry.no_better,
        "after": entry.after, "plateau": entry.plateau, "handoff": entry.compiles > 0, "released_at": now(),
    });
    let mut answer = reply;
    if let Some((next, packet)) = &assigned {
        record["assigned"] = json!(next);
        answer = format!("{answer}\n\nAutomatic assignment:\n{packet}");
    }
    tx.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", params![effect, record.to_string()]).ok()?;
    tx.commit().ok()?;
    let mut write = json!({"kind": "release", "held": true, "function": name, "function_id": function_id, "effect": effect, "saved": true});
    if let Some((next, _)) = &assigned {
        write["assigned"] = json!(next);
    }
    Some((answer, write))
}

/// The claim of an automatically assigned helper's next function, in the release's transaction: the one the app
/// prepared (claim_ahead.py), while it is open, unclaimed and not given up often enough for the app's routing record,
/// and the helper holds nothing else. Its name and receipt, with the token of the claim written.
fn assign(tx: &Connection, slug: &str, project_id: i64, agent_id: i64, released: i64, continuing: &Continuing) -> Option<(String, String)> {
    let next = &continuing.next;
    let at = now();
    if next.slug != slug || next.function_id == released || at - next.at > PREPARED_KEEP || !next.text.contains(&continuing.pending) {
        return None;
    }
    // (after_tool's handoff follows a release that left the helper holding nothing)
    let others: i64 = tx
        .query_row(
            "SELECT COUNT(*) FROM claims c JOIN functions f ON f.id=c.function_id WHERE c.agent_id=? AND f.project_id=? AND c.function_id!=?",
            params![agent_id, project_id, released],
            |row| row.get(0),
        )
        .ok()?;
    let (name, abandons): (String, i64) = tx
        .query_row(
            "SELECT name,abandons FROM functions WHERE id=? AND project_id=? AND status='open' AND gone_mark IS NULL \
             AND id NOT IN (SELECT function_id FROM claims)",
            params![next.function_id, project_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()
        .ok()??;
    if others != 0 || name != next.function || abandons >= continuing.escalate {
        return None;
    }
    // Network._open_claim, and claim_row's "a wait that's over has had its turn"
    tx.execute("INSERT INTO claims VALUES(?,?,?,?)", params![next.function_id, agent_id, at, at + continuing.ttl]).ok()?;
    tx.execute(
        "INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
        params![project_id, agent_id, "claim", name, at],
    )
    .ok()?;
    tx.execute(
        "DELETE FROM waits WHERE function_id=? AND needs_id IN (SELECT id FROM functions WHERE status='matched')",
        [next.function_id],
    )
    .ok()?;
    let token = lease_token(tx, next.function_id, project_id, &name, agent_id)?;
    if token.is_empty() {
        return None;
    }
    let packet = next.text.replacen(&continuing.pending, &format!("claim_token: {token}"), 1);
    Some((name, packet))
}

// ----------------------------------------------------------------------------------------------- the gateway

impl Gateway {
    /// A write tool answered with the database change made here (see the module docs), or None: nothing was written,
    /// and the app answers.
    pub(crate) async fn write_from_here(&self, message: &Value, headers: &HeaderMap, tool: &str, blocked: bool, alone: bool) -> Option<Value> {
        let reply = self.write_inner(message, headers, tool, blocked, alone).await;
        if tool == "release_function" || tool == "release_and_continue" {
            let counter = if reply.is_some() { &self.releases_native } else { &self.releases_declined };
            counter.fetch_add(1, Ordering::Relaxed);
        }
        reply
    }

    async fn write_inner(&self, message: &Value, headers: &HeaderMap, tool: &str, blocked: bool, alone: bool) -> Option<Value> {
        let id = message.get("id").cloned().unwrap_or(Value::Null);
        let arguments = message.pointer("/params/arguments").cloned().unwrap_or_else(|| json!({}));
        let auth = bearer(headers);
        if blocked {
            return None; // (a call still running in the app, a release left behind: the app answers after it)
        }
        let started = Instant::now();
        let state = Arc::new(AtomicU8::new(PENDING));
        let (writes, held, tool_name, asked) = (self.writes.clone(), state.clone(), tool.to_string(), arguments.clone());
        let mut work = tokio::task::spawn_blocking(move || writes.attempt(&held, &auth, &tool_name, &asked, alone));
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

    /// A compile_and_diff miss compiled, scored and recorded here (compiles.rs), or None: the app answers.
    pub(crate) async fn compile_from_here(&self, message: &Value, headers: &HeaderMap, blocked: bool) -> Option<Value> {
        let id = message.get("id").cloned().unwrap_or(Value::Null);
        let arguments = message.pointer("/params/arguments").cloned().unwrap_or_else(|| json!({}));
        let auth = bearer(headers);
        if blocked {
            return None; // (a call still running in the app: the app answers after it, in order)
        }
        let started = Instant::now();
        let state = Arc::new(AtomicU8::new(PENDING));
        let (writes, held, asked) = (self.writes.clone(), state.clone(), arguments.clone());
        let mut work = tokio::task::spawn_blocking(move || writes.compile(&held, &auth, &asked));
        // (the compile itself takes most of this: a plan's timeout is the app's compiler limit)
        let outcome = match tokio::time::timeout(START * 6, &mut work).await {
            Ok(joined) => joined.ok()?,
            Err(_) => {
                if state.compare_exchange(PENDING, CANCELLED, Ordering::SeqCst, Ordering::SeqCst).is_ok() {
                    return None;
                }
                work.await.ok()?
            }
        };
        let (served, write) = outcome?;
        self.answered.fetch_add(1, Ordering::Relaxed);
        self.report_write(&served, "compile_and_diff", &arguments, started, write);
        Some(json!({"jsonrpc": "2.0", "id": id, "result": {
            "content": [{"type": "text", "text": served.text}],
            "structuredContent": {"result": served.text},
            "isError": false}}))
    }

    /// `Gateway::report`, with what the app has to do for the write (app/gateway_writes.py).
    pub(crate) fn report_write(&self, served: &Served, tool: &str, arguments: &Value, started: Instant, write: Value) {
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
    fn json_strings_are_written_as_python_writes_them() {
        assert_eq!(py_json_string("a\"b\\c\n\t\u{1}\u{7f}"), "\"a\\\"b\\\\c\\n\\t\\u0001\\u007f\"");
        assert_eq!(py_json_string("caf\u{e9} \u{2713} \u{1f600}"), "\"caf\\u00e9 \\u2713 \\ud83d\\ude00\"");
    }

    #[test]
    fn an_array_is_split_only_when_it_is_what_json_dumps_writes() {
        assert_eq!(split_array("[]"), Some(vec![]));
        assert_eq!(split_array("[{\"a\": [1, 2], \"b\": \"x, y]\"}, {\"c\": \"\\\", \"}]"), Some(vec!["{\"a\": [1, 2], \"b\": \"x, y]\"}", "{\"c\": \"\\\", \"}"]));
        assert_eq!(split_array("[1,2]"), None);
        assert_eq!(split_array("{\"a\": 1}"), None);
        assert_eq!(split_array("[{\"a\": 1]"), None);
    }

    #[test]
    fn only_what_json_dumps_wrote_is_copied() {
        assert!(dumped_by_python("{\"a\": [1, 2, true, null], \"b\": \"caf\\u00e9 \\n\"}"));
        assert!(!dumped_by_python("{\"a\":1}"));
        assert!(!dumped_by_python("{\"a\": 1.5}"));
        assert!(!dumped_by_python("{\"a\": \"caf\u{e9}\"}"));
        assert!(!dumped_by_python("{\"a\": \"\\u00E9\"}"));
        assert!(!dumped_by_python("{\"a\": \"\\u0041\"}"));
        assert!(!dumped_by_python("{ \"a\": 1}"));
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

    #[test]
    fn a_requests_digest_is_the_one_the_app_makes() {
        let ask = Release {
            function: "f".into(), notes: "caf\u{e9} \"q\"\n".into(), needs: String::new(), not_c: false, move_on: true, claim_token: String::new(),
        };
        assert_eq!(request_digest(true, &ask), "894aec793c558ff8736bdb9dac72e34eade0fea34b59f8de2463851f6a0565cf");
        let plain = Release { notes: String::new(), ..ask };
        assert_eq!(request_digest(false, &plain), "dfd5aabeb351b28eff25aaf1b54f9aa64b725c5a8d3d6151fe22116d19c5e89d");
    }

    #[test]
    fn only_a_plain_release_is_planned() {
        let plan = |v: Value| matches!(Plan::release(&v), Some(Plan::Release(_)));
        assert!(plan(json!({"function": "f", "notes": "n", "claim_token": "t", "needs": "", "move_on": false})));
        assert!(!plan(json!({"function": "f", "not_c": true})));
        assert!(!plan(json!({"function": "f", "needs": "g"})));
        assert!(!plan(json!({"function": "f", "move_on": true})));
        assert!(!plan(json!({"function": "f", "start_from": "x"})));
        assert!(!plan(json!({"function": "f", "next_experiment": {"a": 1}})));
        assert!(!plan(json!({"function": "f", "notes": 5})));
        assert!(plan(json!({"function": "f", "next_experiment": null})));
    }

    #[test]
    fn a_release_requests_digest_is_the_apps() {
        assert_eq!(release_digest("[R] caf\u{e9}"), "6572f04f1d6662ea5e2695a86e50aec06362ca621fbe3a3553ce9a57a6d3ab4b");
    }

    #[test]
    fn a_receipt_of_a_claim_replaces_its_own_request_and_the_last_two_stay() {
        let kept = |claim: &str, request: &str| Receipt { text: format!("{{\"claim\": \"{claim}\", \"request\": \"{request}\", \"reply\": \"r\"}}"), claim: claim.into(), request: request.into(), reply: "r".into() };
        let list = vec![kept("a", "x"), kept("b", "y")];
        assert_eq!(
            saved_receipts(&list, "b", "y", "new").unwrap(),
            "[{\"claim\": \"a\", \"request\": \"x\", \"reply\": \"r\"}, {\"claim\": \"b\", \"request\": \"y\", \"reply\": \"new\"}]"
        );
        assert!(saved_receipts(&list, "c", "z", "n").unwrap().starts_with("[{\"claim\": \"b\""));
    }
}
