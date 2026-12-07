//! More read-only tools the gateway answers itself (the reader's `search_notes`, `resolve_addresses` and the
//! `draft` and `matched` sections of `get_function`), each reproducing its app handler's text exactly:
//! network.py `search_notes`, app/address_lookup.py `resolve` and app/agent_tokens.py `_function_view`.
//!
//! Anything that isn't a plain, exact case is `None`, and the reader and the app answer: a name the app would
//! resolve more loosely, text Python would print differently (its `repr` and `strip` rules are reproduced only for
//! printable ASCII), arguments of another type, a database error. The app's answer to those is its own.

use std::collections::HashSet;

use rusqlite::Connection;
use serde_json::Value;

use super::{field, integer, json_string, now, pattern, rows, stored_text, Project, Py, Row};

/// Python's `json.dumps(..., ensure_ascii=False)` of a string: only quotes, backslashes and control characters.
fn json_raw(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

/// json.dumps(ensure_ascii=False) of a database value.
fn raw(value: &Py) -> String {
    match value {
        Py::Str(s) => json_raw(s),
        other => other.json(),
    }
}

/// Only these argument names: the app's own checks (and its errors) apply to any other.
fn only(arguments: &Value, names: &[&str]) -> bool {
    arguments.as_object().is_some_and(|o| o.keys().all(|k| names.contains(&k.as_str())))
}

/// Printable ASCII: where Python's `strip`, `len` and `repr` agree with Rust's without special cases.
fn plain(text: &str) -> bool {
    text.chars().all(|c| (' '..='~').contains(&c))
}

/// `{text!r}` for what `plain` accepts, or None (a string with both quote marks, a backslash).
fn repr(text: &str) -> Option<String> {
    if !plain(text) || text.contains('\\') {
        return None;
    }
    match (text.contains('\''), text.contains('"')) {
        (false, _) => Some(format!("'{text}'")),
        (true, false) => Some(format!("\"{text}\"")),
        (true, true) => None,
    }
}

/// network._ago
fn ago(created: &Py) -> Option<String> {
    let at = match created {
        Py::None => return Some("never".into()),
        Py::Int(0) => return Some("never".into()),
        Py::Int(i) => *i as f64,
        Py::Float(f) if *f == 0.0 => return Some("never".into()),
        Py::Float(f) if f.is_finite() => *f,
        _ => return None,
    };
    let s = (now() - at) as i64; // int() truncates towards zero, as `as` does
    Some(if s < 120 {
        format!("{s}s ago")
    } else if s < 7200 {
        format!("{}m ago", s / 60)
    } else {
        format!("{}h ago", s / 3600)
    })
}

/// Network.search_notes: the newest 20 notes containing `query` (SQLite's LIKE, as the app asks it), with their
/// authors' names from the catalog.
pub(super) fn search_notes(db: &Connection, catalog: &Connection, project: &Project, arguments: &Value) -> Option<String> {
    if !only(arguments, &["query"]) {
        return None;
    }
    let query = arguments.get("query")?.as_str()?;
    let found = rows(
        db,
        "SELECT n.text,n.created_at,n.agent_id,f.name AS fn FROM notes n LEFT JOIN functions f ON f.id=n.function_id \
         WHERE n.project_id=? AND n.text LIKE ? ORDER BY n.id DESC LIMIT 20",
        &[&project.id, &format!("%{query}%")],
    )?;
    if found.is_empty() {
        return Some(format!("No notes matching {}.", repr(query)?));
    }
    let mut lines = Vec::new();
    for note in &found {
        let author = match field(note, "agent_id")? {
            Py::None => "None".to_string(),
            Py::Int(id) => match rows(catalog, "SELECT id,name FROM agents WHERE id=?", &[id])?.first() {
                Some(agent) => match field(agent, "name")? {
                    Py::Str(name) => name.clone(),
                    _ => return None,
                },
                None => "None".to_string(),
            },
            _ => return None,
        };
        let Py::Str(text) = field(note, "text")? else { return None };
        let function = match field(note, "fn")? {
            Py::Str(name) if !name.is_empty() => name.clone(),
            Py::Str(_) | Py::None => "project".to_string(),
            _ => return None,
        };
        lines.push(format!("- [{function}] ({author}, {}) {text}", ago(field(note, "created_at")?)?));
    }
    Some(lines.join("\n"))
}

// ------------------------------------------------------------------------------------------ resolve_addresses

const COLUMNS: &str = "id,name,unit,vram,rom_offset,size,status";
const SCOPE: &str = "Project-local read-only ownership. No names, boundaries, claims or matching status changed.";

/// address_lookup.image: the file a function came from and where its image starts relative to its address.
type Image = (Option<String>, Option<i64>);

fn image(row: &Row) -> Option<Image> {
    let unit = match field(row, "unit")? {
        Py::Str(s) => Some(s.clone()),
        Py::None => None,
        _ => return None,
    };
    let base = match (field(row, "rom_offset")?, field(row, "vram")?) {
        (Py::Int(offset), Py::Int(vram)) => Some(offset.checked_sub(*vram)?),
        (Py::None, Py::None | Py::Int(_)) | (Py::Int(_), Py::None) => None,
        _ => return None,
    };
    Some((unit, base))
}

/// address_lookup.function_info, as json.dumps writes it.
fn function_info(row: &Row, address: Option<i64>) -> Option<String> {
    let offset = match (address, field(row, "vram")?) {
        (Some(address), Py::Int(vram)) => address.checked_sub(*vram)?.to_string(),
        (Some(_), Py::None) | (None, _) => "0".to_string(),
        _ => return None,
    };
    Some(format!(
        "{{\"function\": {}, \"unit\": {}, \"address\": {}, \"rom_offset\": {}, \"size\": {}, \"status\": {}, \"offset\": {}}}",
        raw(field(row, "name")?),
        raw(field(row, "unit")?),
        raw(field(row, "vram")?),
        raw(field(row, "rom_offset")?),
        raw(field(row, "size")?),
        raw(field(row, "status")?),
        offset
    ))
}

fn candidates(found: &[Row], address: Option<i64>) -> Option<String> {
    let listed: Option<Vec<String>> = found.iter().take(12).map(|r| function_info(r, address)).collect();
    Some(format!("[{}]", listed?.join(", ")))
}

fn symbol_json(row: &Row) -> Option<String> {
    Some(format!(
        "{{\"name\": {}, \"address\": {}, \"size\": {}, \"kind\": {}}}",
        raw(field(row, "name")?),
        raw(field(row, "address")?),
        raw(field(row, "size")?),
        raw(field(row, "kind")?)
    ))
}

fn is_function_kind(row: &Row) -> Option<bool> {
    match field(row, "kind")? {
        Py::Str(kind) => Some(kind == "func" || kind == "function"),
        Py::None => Some(false),
        _ => None,
    }
}

/// A 64-bit address from hex digits (Python's int has no limit; the database's parameters do).
fn hex_address(digits: &str) -> Option<i64> {
    i64::from_str_radix(digits, 16).ok()
}

/// True when the app's looser lookup of a plain identifier (core.py `_loose_functions`: the symbol of a function stored
/// as `symbol@unit`, a name kept in its meta, a C++ method) finds no function either, so the name goes on as a
/// symbol. None for a name that isn't a plain identifier (the lookup also reads units, quotes and parameter lists).
fn nothing_looser(db: &Connection, project: &Project, query: &str) -> Option<bool> {
    if query.len() > 100 || !query.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') || query.is_empty() {
        return None;
    }
    let len = query.len() as i64;
    let like = query.replace('_', "\\_");
    let found = rows(
        db,
        "SELECT 1 AS found FROM functions WHERE project_id=? AND (name=? OR substr(name,1,?)=? \
         OR json_extract(meta,'$.symbol')=? OR json_extract(meta,'$.real')=? \
         OR substr(json_extract(meta,'$.demangled'),1,?)=? \
         OR json_extract(meta,'$.demangled') LIKE ? ESCAPE '\\') LIMIT 1",
        &[&project.id, &query, &(len + 1), &format!("{query}@"), &query, &query, &(len + 1), &format!("{query}("),
          &format!("% {like}(%")],
    )?;
    if !found.is_empty() {
        return Some(false);
    }
    if len >= 4 {
        let methods = rows(
            db,
            "SELECT 1 AS found FROM functions WHERE project_id=? AND json_extract(meta,'$.demangled') LIKE ? ESCAPE '\\' LIMIT 1",
            &[&project.id, &format!("%::{like}(%")],
        )?;
        return Some(methods.is_empty());
    }
    Some(true)
}

/// address_lookup.resolve, for one project's own functions. A name the app would look up loosely (a symbol written
/// as `Class::method`, `name(args)` or `name@unit`), a `context_function` and any argument it would refuse are left
/// to the app.
pub(super) fn resolve_addresses(db: &Connection, agent_id: i64, project: &Project, arguments: &Value) -> Option<String> {
    if !only(arguments, &["queries", "context_function"]) {
        return None;
    }
    match arguments.get("context_function") {
        None => {}
        Some(Value::String(s)) if s.is_empty() => {}
        _ => return None,
    }
    let queries = arguments.get("queries")?.as_array()?;
    if queries.is_empty() || queries.len() > 20 {
        return None;
    }
    let mut asked = Vec::new();
    for q in queries {
        let q = q.as_str()?;
        if !plain(q) || q.trim_matches(' ').is_empty() || q.trim_matches(' ').len() > 200 {
            return None;
        }
        asked.push(q.trim_matches(' ').trim_matches('`').to_string());
    }
    let held = rows(
        db,
        "SELECT f.unit,f.vram,f.rom_offset FROM functions f JOIN claims c ON c.function_id=f.id \
         WHERE f.project_id=? AND c.agent_id=? AND c.expires_at>strftime('%s','now')",
        &[&project.id, &agent_id],
    )?;
    let scopes: HashSet<Image> = held.iter().map(image).collect::<Option<_>>()?;
    let address_like = pattern(&ADDRESS_LIKE, r"\A(?:0[xX][0-9a-fA-F]+|(?:D_|func_)[0-9a-fA-F]{8,16})\z");
    let suffixed = pattern(&SUFFIXED, r"\A(.+)\+(0x[0-9a-fA-F]+|[0-9]+)\z");
    let numeric = pattern(&NUMERIC, r"\A0[xX]([0-9a-fA-F]+)\z");
    let generated = pattern(&GENERATED, r"\A(?:D_|func_)([0-9a-fA-F]{8,16})\z");
    let by_name = format!("SELECT {COLUMNS} FROM functions WHERE project_id=? AND name=?");
    let mut results = Vec::new();
    for query in &asked {
        let exact = rows(db, &by_name, &[&project.id, query])?;
        if exact.is_empty() && !address_like.is_match(query).ok()? && !query.contains('+') && !nothing_looser(db, project, query)? {
            return None; // something the app's looser lookup (core.py _loose_functions) finds: it answers
        }
        if !exact.is_empty() {
            results.push(format!(
                "{{\"query\": {}, \"kind\": {}, \"candidate_count\": {}, \"candidates\": {}}}",
                json_raw(query),
                json_string(if exact.len() == 1 { "function_entry" } else { "ambiguous" }),
                exact.len(),
                candidates(&exact, None)?
            ));
            continue;
        }
        let (mut base, mut offset) = (query.clone(), 0i64);
        if let Some(parts) = suffixed.captures(query).ok()? {
            base = parts.get(1)?.as_str().to_string();
            let amount = parts.get(2)?.as_str();
            offset = match amount.strip_prefix("0x") {
                Some(digits) => hex_address(digits)?,
                None => amount.parse::<i64>().ok()?,
            };
        }
        let mut symbols = rows(db, "SELECT name,address,size,kind FROM symbols WHERE project_id=? AND name=?", &[&project.id, &base])?;
        let named = rows(db, &by_name, &[&project.id, &base])?;
        let digits = numeric
            .captures(&base)
            .ok()?
            .or(generated.captures(&base).ok()?)
            .and_then(|c| c.get(1).map(|m| m.as_str().to_string()));
        let known = match (symbols.first(), named.first()) {
            (Some(symbol), _) => Some(field(symbol, "address")?.clone()),
            (None, Some(function)) => Some(field(function, "vram")?.clone()),
            (None, None) => match &digits {
                Some(digits) => Some(Py::Int(hex_address(digits)?)),
                None => None,
            },
        };
        let address = match known {
            None | Some(Py::None) => {
                results.push(format!(
                    "{{\"query\": {}, \"kind\": \"unknown\", \"candidates\": [], \"next\": {}}}",
                    json_raw(query),
                    json_string("Use the exact stored symbol, or a hexadecimal address from read_data/get_assembly.")
                ));
                continue;
            }
            Some(Py::Int(address)) => address.checked_add(offset)?,
            _ => return None,
        };
        let mut owners = rows(
            db,
            &format!(
                "SELECT {COLUMNS} FROM functions WHERE project_id=? AND vram<=? AND vram+MAX(size,1)>? \
                 ORDER BY unit,rom_offset,name"
            ),
            &[&project.id, &address, &address],
        )?;
        let owner_scopes: HashSet<Image> =
            if named.is_empty() { scopes.clone() } else { named.iter().map(image).collect::<Option<_>>()? };
        if owner_scopes.len() == 1 && owners.len() > 1 {
            let mut scoped = Vec::new();
            for owner in &owners {
                if owner_scopes.contains(&image(owner)?) {
                    scoped.push(owner.clone());
                }
            }
            if !scoped.is_empty() {
                owners = scoped;
            }
        }
        if symbols.is_empty() {
            symbols = rows(
                db,
                "SELECT name,address,size,kind FROM symbols WHERE project_id=? AND address<=? AND address+MAX(size,1)>? \
                 ORDER BY name LIMIT 16",
                &[&project.id, &address, &address],
            )?;
        }
        let mut data = false;
        for symbol in &symbols {
            data |= !is_function_kind(symbol)?;
        }
        let kind = if data {
            "data"
        } else if owners.len() > 1 {
            "ambiguous"
        } else if let Some(owner) = owners.first() {
            match field(owner, "vram")? {
                Py::Int(vram) if *vram == address => "function_entry",
                Py::Int(_) | Py::None => "function_interior",
                _ => return None,
            }
        } else if rows(
            db,
            "SELECT 1 FROM symbols WHERE project_id=? AND kind NOT IN ('func','function') AND address<=? AND address+MAX(size,1)>?",
            &[&project.id, &address, &address],
        )?
        .is_empty()
        {
            "unknown"
        } else {
            "data"
        };
        let next = match kind {
            "ambiguous" => "Choose a full function name or supply context_function to identify the overlay.",
            "data" => "Use read_data for bytes; listed function extents are ownership evidence, not proof this is code.",
            "function_interior" => {
                "The address is inside the listed function; use its canonical name for reads. No entry was created."
            }
            _ => "",
        };
        let listed: Vec<String> = symbols.iter().map(symbol_json).collect::<Option<_>>()?;
        results.push(format!(
            "{{\"query\": {}, \"kind\": {}, \"address\": {}, \"symbols\": [{}], \"candidates\": {}, \"candidate_count\": {}, \
             \"next\": {}}}",
            json_raw(query),
            json_string(kind),
            address,
            listed.join(", "),
            candidates(&owners, Some(address))?,
            owners.len(),
            json_string(next)
        ));
    }
    Some(format!("{{\"results\": [{}], \"scope\": {}}}", results.join(", "), json_string(SCOPE)))
}

static ADDRESS_LIKE: std::sync::OnceLock<fancy_regex::Regex> = std::sync::OnceLock::new();
static SUFFIXED: std::sync::OnceLock<fancy_regex::Regex> = std::sync::OnceLock::new();
static NUMERIC: std::sync::OnceLock<fancy_regex::Regex> = std::sync::OnceLock::new();
static GENERATED: std::sync::OnceLock<fancy_regex::Regex> = std::sync::OnceLock::new();

// ------------------------------------------------------------------------------------------------ get_function

/// agent_tokens.function_view's paging of a supporting section (characters, as Python slices them): the text itself when
/// it fits one page read from the start, else the page with its header.
fn page(text: String, start: i64, limit: i64) -> String {
    let start = start.max(0) as usize;
    let limit = limit.clamp(200, 12000) as usize;
    let length = text.chars().count();
    if start == 0 && length <= limit {
        return text;
    }
    let end = length.min(start.saturating_add(limit));
    let shown: String = text.chars().skip(start).take(end.saturating_sub(start)).collect();
    let next = if end < length { end.to_string() } else { "end".to_string() };
    format!(
        "Reference page {start}:{end} of {length} characters; next start={next}. This may contain partial code; \
         get_candidate returns complete editable C.\n{shown}"
    )
}

/// agent_tokens.function_view for the sections that read the function's own rows alone: `summary` of a function that
/// isn't open, `draft`, `matched`, `history`, and `quality` and `experiment` of one nothing was saved for. The paged reading of a long text or one asked from an offset, and every other section, are the app's.
pub(super) fn get_function(db: &Connection, slug: &str, arguments: &Value) -> Option<String> {
    if !only(arguments, &["function", "section", "start", "limit"]) {
        return None;
    }
    let section = match arguments.get("section") {
        None => "summary",
        Some(v) => v.as_str()?,
    };
    let start = integer(arguments, "start", 0)?;
    integer(arguments, "limit", 6000)?;
    let name = arguments.get("function")?.as_str()?;
    let found = rows(
        db,
        "SELECT f.id,f.name,f.status,f.n_insns,f.best_score FROM functions f JOIN projects p ON p.id=f.project_id \
         WHERE p.slug=? AND f.name=?",
        &[&slug, &name],
    )?;
    let function = found.first()?;
    let Py::Int(id) = field(function, "id")? else { return None };
    if section == "summary" {
        // The hints that follow the line (a stub, a closer attempt under another profile, the neighbours' compiler
        // level) are only ever given for an open function, and those need the app's analysis.
        let Py::Str(status) = field(function, "status")? else { return None };
        if status == "open" {
            return None;
        }
        let score = match field(function, "best_score")? {
            Py::None => "unavailable".to_string(),
            other => other.str(),
        };
        return Some(format!(
            "{}: {status}; {} instructions; saved historical score {score}.\nUse section=brief for a working packet, \
             candidate for complete editable C, history/quality/notes for evidence, or get_assembly for instruction \
             pages. Supporting sections accept character offsets start/limit.",
            field(function, "name")?.str(),
            field(function, "n_insns")?.str()
        ));
    }
    if section == "history" {
        return Some(page(history_text(db, *id)?, start, integer(arguments, "limit", 6000)?));
    }
    if section == "experiment" || section == "quality" {
        return saved_nothing(db, *id, section, start, integer(arguments, "limit", 6000)?);
    }
    let column = match section {
        "draft" => "seed",
        "matched" => "matched_source",
        _ => return None,
    };
    let stored = {
        let mut statement = db.prepare_cached(&format!("SELECT {column} FROM functions WHERE id=?")).ok()?;
        let mut found = statement.query([id]).ok()?;
        let row = found.next().ok()??;
        stored_text(db, row.get_ref(0).ok()?)?
    };
    let text = stored.filter(|t| !t.is_empty());
    if section == "draft" {
        return Some(match text {
            Some(seed) => format!("Stored machine draft (not the current candidate):\n```c\n{seed}\n```"),
            None => "No stored machine draft. Use section=candidate for existing C.".into(),
        });
    }
    let shown = match text {
        Some(source) => format!("```c\n{source}\n```"),
        None => "No verified matched source; use section=candidate for the current attempt.".into(),
    };
    // (a matched function's C is paged only when asked to or over what a tool can return)
    if start <= 0 && shown.chars().count() <= 40000 {
        Some(shown)
    } else {
        Some(page(shown, start, integer(arguments, "limit", 6000)?))
    }
}

static CONCERN: std::sync::OnceLock<fancy_regex::Regex> = std::sync::OnceLock::new();

/// The `quality` and `experiment` sections of a function nothing was saved for: no report, no checkpoint (quality), no
/// planned experiment (experiment), and no note of the last 20 that could read as a concern. Anything saved is the
/// app's to show (it rebuilds alternatives from attempts, and an experiment checks the helper's candidate).
fn saved_nothing(db: &Connection, function: i64, section: &str, start: i64, limit: i64) -> Option<String> {
    let absent = |key: String| -> Option<bool> {
        Some(rows(db, "SELECT 1 AS found FROM settings WHERE key=?", &[&key])?.is_empty())
    };
    let text = if section == "experiment" {
        if !absent(format!("agent-experiment:{function}"))? {
            return None;
        }
        "No structured next experiment is saved."
    } else {
        if !absent(format!("candidate-quality:{function}"))? || !absent(format!("permuter-checkpoint:{function}"))? {
            return None;
        }
        let concern = pattern(
            &CONCERN,
            r"(?i)\bwrong (?:C|logic|code)\b|\b(?:missing|omits?|never resets?) (?:the )?(?:counter|reset|store|initialization)\b|uninitialized|undefined behavio[u]?r|semantically (?:incorrect|invalid)|invalid historical|historical[^.\n]{0,100}(?:invalid|incorrect)",
        );
        for note in rows(db, "SELECT text FROM notes WHERE function_id=? ORDER BY id DESC LIMIT 20", &[&function])? {
            match field(&note, "text")? {
                Py::None => {}
                // (the pattern's word boundaries and case folding are reproduced for ASCII only)
                Py::Str(text) if text.is_ascii() && !concern.is_match(text).ok()? => {}
                _ => return None,
            }
        }
        "Agent concerns are hypotheses, not semantic proofs. Alternatives retain their recorded scores; compile and judge \
         them again in the current context. Best C and exact-match status are unchanged."
    };
    Some(page(text.to_string(), start, limit))
}

/// agent_tokens.tried_summary and agent_tokens.history, joined as `_function_view` does for section=history.
fn history_text(db: &Connection, function: i64) -> Option<String> {
    let tried = rows(
        db,
        "SELECT family,SUM(trials) AS trials,MIN(best_score) AS best FROM \
         (SELECT * FROM agent_variant_runs WHERE function_id=? ORDER BY id DESC LIMIT 20) \
         GROUP BY family ORDER BY trials DESC LIMIT 4",
        &[&function],
    )?;
    let mut text = String::new();
    if !tried.is_empty() {
        let mut parts = Vec::new();
        for r in &tried {
            let best = match field(r, "best")? {
                Py::None => "unknown".to_string(),
                other => other.str(),
            };
            parts.push(format!(
                "{}: {} trials, best score {best}",
                field(r, "family")?.str(),
                field(r, "trials")?.str()
            ));
        }
        text = format!(
            "Already tried (recent recorded batches): {}. Historical settings may differ; families are not exhausted. \
             Details: get_function(section=\"history\").\n",
            parts.join("; ")
        );
    }
    let attempts = rows(
        db,
        "SELECT a.id,a.agent_id,a.score,COALESCE(a.source_digest,a.source_hash) AS digest,h.summary FROM main.attempts a \
         LEFT JOIN attempt_hints h ON h.attempt_id=a.id WHERE a.function_id=? ORDER BY a.id DESC LIMIT 100",
        &[&function],
    )?;
    if attempts.is_empty() {
        return Some(text + "No attempt history.");
    }
    let mut best: Option<Py> = None;
    let mut agents: Vec<Py> = Vec::new();
    for r in &attempts {
        match field(r, "score")? {
            Py::None => {}
            score @ Py::Int(_) => match &best {
                Some(Py::Int(held)) if matches!(score, Py::Int(s) if s >= held) => {}
                _ => best = Some(score.clone()),
            },
            _ => return None,
        }
        let agent = field(r, "agent_id")?;
        if !matches!(agent, Py::Int(_) | Py::None) {
            return None;
        }
        if !agents.contains(agent) {
            agents.push(agent.clone());
        }
    }
    let mut fingerprints: Vec<String> = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();
    for r in &attempts {
        let digest = match field(r, "digest")? {
            Py::Str(d) if !d.is_empty() => d.clone(),
            Py::Str(_) | Py::None => format!("legacy-{}", field(r, "id")?.str()),
            _ => return None,
        };
        if !digest.is_ascii() {
            return None;
        }
        let key: String = digest.chars().take(12).collect();
        if seen.insert(key.clone()) {
            let summary = match field(r, "summary")? {
                Py::Str(s) if !s.is_empty() => s.clone(),
                Py::Str(_) | Py::None => match field(r, "score")? {
                    Py::None => "compile error".to_string(),
                    score => format!("score {}", score.str()),
                },
                _ => return None,
            };
            fingerprints.push(format!("{key}: {summary}"));
        }
        if fingerprints.len() == 4 {
            break;
        }
    }
    let reuse = rows(db, "SELECT COUNT(*) AS n FROM reuse_trials WHERE function_id=?", &[&function])?;
    Some(format!(
        "{text}\nAutomatic reuse/repair trials recorded: {}.\nRecent history: {} attempts, {} agents; best historical \
         score {}. Latest distinct sources: {}. Scores may use older headers/settings. Read existing notes before \
         repeating approaches.\n",
        field(reuse.first()?, "n")?.str(),
        attempts.len(),
        agents.len(),
        best.map_or("none".to_string(), |b| b.str()),
        fingerprints.join("; ")
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strings_dump_without_ascii_escapes() {
        assert_eq!(json_raw("caf\u{e9} \"q\" \\ \n\u{1}\u{7f}"), "\"caf\u{e9} \\\"q\\\" \\\\ \\n\\u0001\u{7f}\"");
    }

    #[test]
    fn floats_print_as_percent_g() {
        for (value, python) in [(1.0, "1"), (0.5, "0.5"), (123456.0, "123456"), (1234567.0, "1.23457e+06"), (0.0001, "0.0001"),
                                (0.00001234, "1.234e-05"), (-2.5, "-2.5"), (0.0, "0"), (-0.0, "-0"), (9.999995, "10"),
                                (999999.5, "1e+06"), (100000.0, "100000"), (3.14159265, "3.14159"), (1e-6, "1e-06")] {
            assert_eq!(percent_g(value), python, "{value}");
        }
        assert_eq!(percent_g(f64::NAN), "nan");
        assert_eq!(percent_g(f64::NEG_INFINITY), "-inf");
    }

    #[test]
    fn repr_follows_pythons_quoting_for_plain_text() {
        assert_eq!(repr("abc").as_deref(), Some("'abc'"));
        assert_eq!(repr("it's").as_deref(), Some("\"it's\""));
        assert_eq!(repr("say \"x\" and 'y'"), None);
        assert_eq!(repr("a\\b"), None);
        assert_eq!(repr("caf\u{e9}"), None);
    }

    #[test]
    fn ages_are_python_s_ago() {
        assert_eq!(ago(&Py::None).as_deref(), Some("never"));
        assert_eq!(ago(&Py::Float(0.0)).as_deref(), Some("never"));
        assert_eq!(ago(&Py::Float(now() - 30000.5)).as_deref(), Some("8h ago"));
        assert_eq!(ago(&Py::Float(now() - 3000.0)).as_deref(), Some("50m ago"));
        assert_eq!(ago(&Py::Str("x".into())), None);
    }
}

// ---------------------------------------------------------------------------------------------------- read_data

/// Python's `format(value, "g")`: six significant digits, no trailing zeros, an exponent below 1e-4 and from 1e6.
fn percent_g(f: f64) -> String {
    if f.is_nan() {
        return "nan".into();
    }
    if f.is_infinite() {
        return (if f > 0.0 { "inf" } else { "-inf" }).into();
    }
    let sign = if f.is_sign_negative() { "-" } else { "" };
    if f == 0.0 {
        return format!("{sign}0");
    }
    let magnitude = f.abs();
    let scientific = format!("{magnitude:.5e}");
    let (mantissa, exponent) = scientific.split_once('e').expect("an exponent");
    let exponent: i32 = exponent.parse().expect("a number");
    let trim = |text: &str| -> String {
        if text.contains('.') { text.trim_end_matches('0').trim_end_matches('.').to_string() } else { text.to_string() }
    };
    if !(-4..6).contains(&exponent) {
        return format!("{sign}{}e{}{:02}", trim(mantissa), if exponent < 0 { '-' } else { '+' }, exponent.abs());
    }
    let places = (5 - exponent) as usize;
    format!("{sign}{}", trim(&format!("{magnitude:.places$}")))
}

/// Network.read_data for a ROM project, when the address lies in a split segment of the image (the engine's reader
/// then reads the ROM at that segment's offset). Bytes outside any segment (the loaded images' raw data, unbacked
/// memory), a name that doesn't resolve, and arguments of another type are the app's.
pub(super) fn read_data(db: &Connection, project: &Project, arguments: &Value) -> Option<String> {
    use std::io::{Read, Seek, SeekFrom};
    if !only(arguments, &["what", "length"]) {
        return None;
    }
    let what = arguments.get("what")?.as_str()?;
    let length = integer(arguments, "length", 64)?;
    let image = project.read.as_ref()?;
    if !plain(what) {
        return None;
    }
    let what = what.trim_matches(' ');
    let symbols = super::symbols_for(db, project.id)?;
    let literal = pattern(&DATA_ADDRESS, r"^(?:0x(?=[0-9A-Fa-f]{1,8}$)|(?=[0-9A-Fa-f]{8}$))([0-9A-Fa-f]+)$");
    let address = match literal.captures(what).ok()? {
        Some(found) => i64::from_str_radix(found.get(1)?.as_str(), 16).ok()?,
        None => symbols.resolve(what)?,
    };
    let length = length.clamp(4, 512);
    let head = format!("{} at 0x{address:08X}", symbols.label(address));
    let segment = image
        .segments
        .iter()
        .find(|(start, end, vram)| *vram <= address && address + length <= vram + (end - start))?;
    let at = segment.0 + address - segment.2;
    let data = {
        let mut file = std::fs::File::open(&image.file).ok()?;
        let size = file.metadata().ok()?.len() as i64;
        if at < 0 {
            return None;
        }
        let wanted = (size - at).clamp(0, length) as usize;
        let mut buffer = vec![0u8; wanted];
        if wanted > 0 {
            file.seek(SeekFrom::Start(at as u64)).ok()?;
            file.read_exact(&mut buffer).ok()?;
        }
        buffer
    };
    let mut out = vec![head];
    for (i, chunk) in data.chunks(16).enumerate() {
        let hex: Vec<String> = chunk.iter().map(|b| format!("{b:02x}")).collect();
        let text: String = chunk.iter().map(|&c| if (32..127).contains(&c) { c as char } else { '.' }).collect();
        out.push(format!("  {:08X}: {:<47}  {text}", address + (i * 16) as i64, hex.join(" ")));
    }
    let words: Vec<u32> = data
        .chunks_exact(4)
        .map(|w| {
            let bytes = [w[0], w[1], w[2], w[3]];
            if image.big_endian { u32::from_be_bytes(bytes) } else { u32::from_le_bytes(bytes) }
        })
        .collect();
    let (low, high) = image.ram;
    let pointers: Vec<String> = words
        .iter()
        .enumerate()
        .filter(|(_, w)| low <= **w as i64 && (**w as i64) < high)
        .map(|(i, w)| format!("+0x{:X}: {}", 4 * i, symbols.label(*w as i64)))
        .collect();
    if !pointers.is_empty() {
        out.push(format!("words that look like addresses: {}", pointers.iter().take(16).cloned().collect::<Vec<_>>().join(", ")));
    }
    let floats: Vec<f64> = words.iter().take(8).map(|w| f32::from_bits(*w) as f64).collect();
    if floats.iter().any(|f| 1e-6 < f.abs() && f.abs() < 1e7) {
        out.push(format!("as f32: {}", floats.iter().map(|f| percent_g(*f)).collect::<Vec<_>>().join(", ")));
    }
    Some(out.join("\n"))
}

static DATA_ADDRESS: std::sync::OnceLock<fancy_regex::Regex> = std::sync::OnceLock::new();
