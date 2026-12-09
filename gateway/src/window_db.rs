//! Direct read-only SQLite answers for high-frequency window GET endpoints.
//!
//! Answers pure-SQLite window reads directly from `decomp.db` (and `project-databases/<id>.sqlite3`)
//! without touching Python or the reader subprocess. Any auth mismatch, missing database, unsupported
//! query, or SQLite error returns `None` so `window.rs` falls back to the reader/app unchanged.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use axum::http::{header, HeaderMap, Method, Uri};
use flate2::read::ZlibDecoder;
use regex::Regex;
use rusqlite::{Connection, OpenFlags};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

const TOKEN_AGENT: &str = "decompdecomp-window/";
const EVENTS_PER_ASK: i64 = 200;
const MODELS_TO_AGREE: i64 = 2;

#[derive(Clone, Debug)]
pub struct WindowDb {
    catalog_path: PathBuf,
    window_secret: String,
}

impl WindowDb {
    pub fn new(catalog_path: PathBuf, window_secret: String) -> Option<WindowDb> {
        if window_secret.is_empty() {
            return None;
        }
        Some(WindowDb { catalog_path, window_secret })
    }

    pub fn from_config(
        window_db: Option<&str>,
        state: Option<&str>,
        window_secret: Option<String>,
    ) -> Option<WindowDb> {
        let secret = window_secret.filter(|s| !s.is_empty())?;
        let catalog_path = if let Some(path) = window_db {
            PathBuf::from(path)
        } else if let Some(state_path) = state {
            Path::new(state_path).parent()?.join("decomp.db")
        } else {
            return None;
        };
        Self::new(catalog_path, secret)
    }

    /// Match the app's guard for direct window reads: no `Origin` header, and a `User-Agent` carrying
    /// the per-launch window secret (`decompdecomp-window/<secret>`).
    fn authorized(&self, headers: &HeaderMap) -> bool {
        if headers.contains_key(header::ORIGIN) {
            return false;
        }
        let ua = headers.get(header::USER_AGENT).and_then(|v| v.to_str().ok()).unwrap_or("");
        let token = token_of(ua);
        constant_time_eq(token.as_bytes(), self.window_secret.as_bytes())
    }

    fn project_db_path(&self, pid: i64) -> PathBuf {
        if let Some(parent) = self.catalog_path.parent() {
            let split = parent.join("project-databases").join(format!("{pid}.sqlite3"));
            if split.is_file() {
                return split;
            }
        }
        self.catalog_path.clone()
    }

    /// Answer a supported read-only window GET request, or return `None` to fall back to reader/app.
    pub fn answer(&self, method: &Method, uri: &Uri, headers: &HeaderMap) -> Option<Value> {
        if method != Method::GET || !self.authorized(headers) {
            return None;
        }
        let query = crate::window::pairs(uri.query().unwrap_or(""));
        match uri.path() {
            "/api/stats" => {
                let slug = query_param(&query, "slug").filter(|s| !s.is_empty())?;
                self.stats(slug)
            }
            "/api/events" => {
                if query_param(&query, "recent").is_some_and(|v| !v.is_empty()) {
                    return None;
                }
                let after = match query_param(&query, "after") {
                    Some(raw) if !raw.is_empty() && raw.bytes().all(|b| b.is_ascii_digit()) => {
                        Some(raw.parse::<i64>().ok()?)
                    }
                    _ => None,
                };
                self.events_after(after, EVENTS_PER_ASK)
            }
            "/api/knowledge" => {
                let slug = query_param(&query, "slug").filter(|s| !s.is_empty())?;
                self.knowledge(slug)
            }
            "/api/attempt-history" => {
                let slug = query_param(&query, "slug").filter(|s| !s.is_empty())?;
                let function = query_param(&query, "function").filter(|s| !s.is_empty())?;
                let before = match query_param(&query, "before") {
                    Some(raw) if !raw.is_empty() => raw.parse::<i64>().ok()?,
                    _ => 0,
                };
                let attempt = match query_param(&query, "attempt") {
                    Some(raw) if !raw.is_empty() => Some(raw.parse::<i64>().ok()?),
                    _ => None,
                };
                self.attempt_history(slug, function, before, attempt)
            }
            "/api/reimport-attempt-history" => {
                let slug = query_param(&query, "slug").filter(|s| !s.is_empty())?;
                let before = match query_param(&query, "before") {
                    Some(raw) if !raw.is_empty() => raw.parse::<i64>().ok()?,
                    _ => 0,
                };
                let attempt = match query_param(&query, "attempt") {
                    Some(raw) if !raw.is_empty() => Some(raw.parse::<i64>().ok()?),
                    _ => None,
                };
                self.reimport_attempt_history(slug, before, attempt)
            }
            "/api/projects" => {
                if query_param(&query, "brief") != Some("1") {
                    return None;
                }
                self.projects_brief()
            }
            _ => None,
        }
    }

    /// Exact match for `GuiMixin.stats(slug)` in `src/decompnet/app/engine/gui.py`.
    fn stats(&self, slug: &str) -> Option<Value> {
        let catalog = open_readonly(&self.catalog_path)?;
        let pid: i64 = catalog
            .query_row("SELECT id FROM projects WHERE slug=?1", [slug], |r| r.get(0))
            .ok()?;

        let mut names: HashMap<i64, String> = HashMap::new();
        {
            let mut stmt = catalog.prepare("SELECT id, name FROM agents").ok()?;
            let rows = stmt
                .query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?)))
                .ok()?;
            for row in rows {
                let (id, name) = row.ok()?;
                names.insert(id, name);
            }
        }

        let proj_path = self.project_db_path(pid);
        let split_conn = if proj_path != self.catalog_path {
            Some(open_readonly(&proj_path)?)
        } else {
            None
        };
        let proj = split_conn.as_ref().unwrap_or(&catalog);

        #[derive(Default)]
        struct AgentHistory {
            compiles: i64,
            worked: HashSet<i64>,
            improved: HashSet<i64>,
            last: Option<f64>,
        }

        let mut history: HashMap<i64, AgentHistory> = HashMap::new();
        let mut best: HashMap<i64, i64> = HashMap::new();
        {
            let mut stmt = proj
                .prepare(
                    "SELECT t.id, t.function_id, t.agent_id, t.compiled, t.score, t.created_at, f.n_insns \
                     FROM functions f JOIN attempts t ON t.function_id=f.id \
                     WHERE f.project_id=?1 ORDER BY t.function_id, t.id",
                )
                .ok()?;
            let rows = stmt
                .query_map([pid], |r| {
                    Ok((
                        r.get::<_, i64>(1)?,
                        r.get::<_, Option<i64>>(2)?,
                        r.get::<_, i64>(3)?,
                        r.get::<_, Option<i64>>(4)?,
                        r.get::<_, Option<f64>>(5)?,
                        r.get::<_, Option<i64>>(6)?,
                    ))
                })
                .ok()?;
            for row in rows {
                let (fid, aid_opt, compiled, score_opt, created_at, n_insns) = row.ok()?;
                if let Some(aid) = aid_opt {
                    let entry = history.entry(aid).or_default();
                    entry.compiles += 1;
                    entry.worked.insert(fid);
                    if let Some(at) = created_at {
                        entry.last = Some(entry.last.map_or(at, |prev| prev.max(at)));
                    }
                    if compiled != 0 {
                        if let Some(score) = score_opt {
                            let prev_best = best.get(&fid).copied().unwrap_or(n_insns.unwrap_or(0) * 100);
                            if score >= 0 && score < prev_best {
                                entry.improved.insert(fid);
                            }
                        }
                    }
                }
                if compiled != 0 {
                    if let Some(score) = score_opt {
                        best.entry(fid)
                            .and_modify(|b| *b = (*b).min(score))
                            .or_insert(score);
                    }
                }
            }
        }

        let mut matched: HashMap<String, i64> = HashMap::new();
        {
            let mut stmt = proj
                .prepare(
                    "SELECT matched_agent_id, COUNT(*) FROM functions \
                     WHERE project_id=?1 AND status='matched' GROUP BY matched_agent_id",
                )
                .ok()?;
            let rows = stmt
                .query_map([pid], |r| Ok((r.get::<_, Option<i64>>(0)?, r.get::<_, i64>(1)?)))
                .ok()?;
            for row in rows {
                let (aid_opt, count) = row.ok()?;
                if let Some(name) = aid_opt.and_then(|aid| names.get(&aid)) {
                    matched.insert(name.clone(), count);
                }
            }
        }

        let mut polished: HashMap<String, i64> = HashMap::new();
        {
            let mut stmt = proj
                .prepare(
                    "SELECT agent_id, COUNT(DISTINCT detail) FROM events \
                     WHERE project_id=?1 AND kind='readable' GROUP BY agent_id",
                )
                .ok()?;
            let rows = stmt
                .query_map([pid], |r| Ok((r.get::<_, Option<i64>>(0)?, r.get::<_, i64>(1)?)))
                .ok()?;
            for row in rows {
                let (aid_opt, count) = row.ok()?;
                if let Some(name) = aid_opt.and_then(|aid| names.get(&aid)) {
                    polished.insert(name.clone(), count);
                }
            }
        }

        let mut board: Vec<(i64, i64, Value)> = Vec::new();
        for (aid, r) in &history {
            let Some(name) = names.get(aid) else { continue };
            let m = matched.remove(name).unwrap_or(0);
            let p = polished.remove(name).unwrap_or(0);
            let imp = r.improved.len() as i64;
            board.push((
                m,
                r.compiles,
                json!({
                    "agent": name,
                    "compiles": r.compiles,
                    "worked": r.worked.len(),
                    "matched": m,
                    "last": r.last,
                    "polished": p,
                    "improved": imp,
                }),
            ));
        }
        for (name, m) in matched {
            let p = polished.remove(&name).unwrap_or(0);
            board.push((
                m,
                0,
                json!({
                    "agent": name,
                    "compiles": 0,
                    "matched": m,
                    "last": Value::Null,
                    "polished": p,
                    "improved": 0,
                }),
            ));
        }
        for (name, p) in polished {
            board.push((
                0,
                0,
                json!({
                    "agent": name,
                    "compiles": 0,
                    "matched": 0,
                    "polished": p,
                    "last": Value::Null,
                    "improved": 0,
                }),
            ));
        }
        board.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| b.1.cmp(&a.1)));
        let agents: Vec<Value> = board.into_iter().map(|(_, _, v)| v).collect();

        let now = SystemTime::now().duration_since(UNIX_EPOCH).ok()?.as_secs_f64();
        let mut per_hour = [0i64; 24];
        {
            let mut stmt = proj
                .prepare(
                    "SELECT matched_at FROM functions \
                     WHERE project_id=?1 AND status='matched' AND matched_at > ?2",
                )
                .ok()?;
            let rows = stmt
                .query_map(rusqlite::params![pid, now - 86400.0], |r| r.get::<_, Option<f64>>(0))
                .ok()?;
            for row in rows {
                if let Some(matched_at) = row.ok()? {
                    let bucket = ((now - matched_at) / 3600.0).floor() as i64;
                    let idx = (23 - bucket.clamp(0, 23)) as usize;
                    per_hour[idx] += 1;
                }
            }
        }

        let compiles_last_hour: i64 = proj
            .query_row(
                "SELECT COUNT(*) FROM attempts t JOIN functions f ON f.id=t.function_id \
                 WHERE f.project_id=?1 AND t.created_at > ?2",
                rusqlite::params![pid, now - 3600.0],
                |r| r.get(0),
            )
            .ok()?;

        Some(json!({
            "agents": agents,
            "matches_per_hour": per_hour,
            "compiles_last_hour": compiles_last_hour,
        }))
    }

    /// Exact match for `GuiMixin.events_after(after, limit)` when using the single catalog DB
    /// (falls back to upstream when per-project `activity_index` sync is active).
    fn events_after(&self, after: Option<i64>, limit: i64) -> Option<Value> {
        let catalog = open_readonly(&self.catalog_path)?;
        // If per-project databases / activity_index are active, let the app run `activity_index.sync`.
        if catalog
            .query_row("SELECT 1 FROM settings WHERE key='activity-index-ready'", [], |_| Ok(()))
            .is_ok()
        {
            return None;
        }
        if let Some(parent) = self.catalog_path.parent() {
            let split_dir = parent.join("project-databases");
            if split_dir.is_dir()
                && std::fs::read_dir(&split_dir)
                    .ok()
                    .is_some_and(|mut d| d.any(|e| e.ok().is_some_and(|f| f.path().extension().is_some_and(|x| x == "sqlite3"))))
            {
                return None;
            }
        }

        let last: i64 = catalog
            .query_row("SELECT COALESCE(MAX(id), 0) FROM events", [], |r| r.get(0))
            .ok()?;
        let Some(after_id) = after else {
            return Some(json!({"last": last, "events": []}));
        };

        let mut stmt = catalog
            .prepare(
                "SELECT e.id, e.kind, e.detail, e.created_at, a.name AS agent, p.slug, p.name AS project \
                 FROM events e \
                 JOIN projects p ON p.id=e.project_id \
                 LEFT JOIN agents a ON a.id=e.agent_id \
                 WHERE NOT (COALESCE(a.name, '') IN ('progress-judge', '@progress-judge') \
                            OR COALESCE(a.name, '') LIKE 'progress-judge.%') \
                   AND e.kind IN ('match','link','autopilot','compiler','reopen','not_c','knowledge',\
                                  'collab','import','reimport','files','paused','stopped','regression') \
                   AND e.id > ?1 AND e.id <= ?2 \
                 ORDER BY e.id LIMIT ?3",
            )
            .ok()?;
        let rows = stmt
            .query_map(rusqlite::params![after_id, last, limit], |r| {
                Ok(json!({
                    "id": r.get::<_, i64>(0)?,
                    "kind": r.get::<_, Option<String>>(1)?,
                    "detail": r.get::<_, Option<String>>(2)?,
                    "created_at": r.get::<_, Option<f64>>(3)?,
                    "agent": r.get::<_, Option<String>>(4)?,
                    "slug": r.get::<_, String>(5)?,
                    "project": r.get::<_, String>(6)?,
                }))
            })
            .ok()?;

        let mut events = Vec::new();
        for row in rows {
            events.push(row.ok()?);
        }
        let out_last = if events.len() as i64 == limit {
            events.last()?.get("id")?.as_i64()?
        } else {
            last
        };
        Some(json!({"last": out_last, "events": events}))
    }

    /// Exact match for `Knowledge.listing(slug, profile=False)` in `src/decompnet/app/knowledge.py`.
    fn knowledge(&self, slug: &str) -> Option<Value> {
        let catalog = open_readonly(&self.catalog_path)?;
        let (pid, catalog_cfg): (i64, String) = catalog
            .query_row("SELECT id, config FROM projects WHERE slug=?1", [slug], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })
            .ok()?;

        let proj_path = self.project_db_path(pid);
        let split_conn = if proj_path != self.catalog_path {
            Some(open_readonly(&proj_path)?)
        } else {
            None
        };
        let proj = split_conn.as_ref().unwrap_or(&catalog);

        let cfg_text: String = if split_conn.is_some() {
            proj.query_row("SELECT config FROM projects WHERE id=?1", [pid], |r| r.get(0))
                .unwrap_or(catalog_cfg)
        } else {
            catalog_cfg
        };
        let cfg: Value = serde_json::from_str(&cfg_text).ok()?;
        let auto = is_truthy(cfg.get("knowledge_auto"));

        struct KnowledgeRow {
            id: i64,
            text: String,
            status: String,
            created_at: Option<f64>,
        }
        let mut rows: Vec<KnowledgeRow> = Vec::new();
        {
            let mut stmt = proj
                .prepare(
                    "SELECT k.id, k.text, k.status, k.created_at \
                     FROM knowledge k \
                     WHERE k.project_id=?1 AND k.status != 'rejected' \
                     ORDER BY k.id DESC",
                )
                .ok()?;
            let mapped = stmt
                .query_map([pid], |r| {
                    Ok(KnowledgeRow {
                        id: r.get(0)?,
                        text: r.get(1)?,
                        status: r.get(2)?,
                        created_at: r.get(3)?,
                    })
                })
                .ok()?;
            for row in mapped {
                rows.push(row.ok()?);
            }
        }
        if rows.is_empty() {
            return Some(json!({"auto": auto, "models_to_agree": MODELS_TO_AGREE, "items": []}));
        }

        let mut support: HashMap<i64, BTreeSet<String>> = HashMap::new();
        {
            let mut stmt = proj
                .prepare(
                    "SELECT s.knowledge_id, s.model \
                     FROM knowledge_support s \
                     JOIN knowledge k ON k.id=s.knowledge_id \
                     WHERE k.project_id=?1",
                )
                .ok()?;
            let mapped = stmt
                .query_map([pid], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?)))
                .ok()?;
            for row in mapped {
                let (kid, model) = row.ok()?;
                support.entry(kid).or_default().insert(model);
            }
        }

        struct EvidenceRow {
            knowledge_id: i64,
            text: String,
            agent_id: Option<i64>,
        }
        let mut evidence_rows: Vec<EvidenceRow> = Vec::new();
        {
            let mut stmt = proj
                .prepare(
                    "SELECT e.knowledge_id, e.text, e.agent_id \
                     FROM knowledge_evidence e \
                     JOIN knowledge k ON k.id=e.knowledge_id \
                     WHERE k.project_id=?1 AND k.status != 'rejected' \
                     ORDER BY e.id",
                )
                .ok()?;
            let mapped = stmt
                .query_map([pid], |r| {
                    Ok(EvidenceRow {
                        knowledge_id: r.get(0)?,
                        text: r.get(1)?,
                        agent_id: r.get(2)?,
                    })
                })
                .ok()?;
            for row in mapped {
                evidence_rows.push(row.ok()?);
            }
        }

        let names = if evidence_rows.is_empty() {
            HashMap::new()
        } else {
            load_agent_names(&catalog)?
        };

        let word_re = word_regex();
        let mut all_words: BTreeSet<String> = BTreeSet::new();
        for row in &evidence_rows {
            for m in word_re.find_iter(&row.text) {
                all_words.insert(m.as_str().to_string());
            }
        }

        let mut functions: HashSet<String> = HashSet::new();
        if !all_words.is_empty() {
            let words_json = serde_json::to_string(&all_words.into_iter().collect::<Vec<_>>()).ok()?;
            let mut stmt = proj
                .prepare(
                    "SELECT name FROM functions \
                     WHERE project_id=?1 AND name IN (SELECT value FROM json_each(?2))",
                )
                .ok()?;
            let mapped = stmt
                .query_map(rusqlite::params![pid, words_json], |r| r.get::<_, String>(0))
                .ok()?;
            for row in mapped {
                functions.insert(row.ok()?);
            }
        }

        let examples: Vec<(&EvidenceRow, ExampleDetails)> = evidence_rows
            .iter()
            .map(|row| (row, example_details(&row.text)))
            .collect();

        let all_revisions: BTreeSet<String> = examples
            .iter()
            .flat_map(|(_, d)| d.revisions.iter().cloned())
            .collect();

        let mut trials: HashMap<String, Value> = HashMap::new();
        if !all_revisions.is_empty()
            && proj
                .query_row(
                    "SELECT 1 FROM sqlite_master WHERE name='compiler_trial_evidence'",
                    [],
                    |_| Ok(()),
                )
                .is_ok()
        {
            let rev_json = serde_json::to_string(&all_revisions.into_iter().collect::<Vec<_>>()).ok()?;
            let mut stmt = proj
                .prepare(
                    "SELECT t.id, t.record, f.name \
                     FROM compiler_trial_evidence t \
                     JOIN functions f ON f.id=t.function_id \
                     WHERE t.project_id=?1 AND t.id IN (SELECT value FROM json_each(?2))",
                )
                .ok()?;
            let mapped = stmt
                .query_map(rusqlite::params![pid, rev_json], |r| {
                    Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?, r.get::<_, String>(2)?))
                })
                .ok()?;
            for row in mapped {
                let (id, record_text, fn_name) = row.ok()?;
                let record: Value = serde_json::from_str(&record_text).ok()?;
                if let Some(result) = record.get("result").and_then(Value::as_object) {
                    trials.insert(
                        id.clone(),
                        json!({
                            "id": id,
                            "function": fn_name,
                            "compiler": record.get("compiler").cloned().unwrap_or(Value::Null),
                            "flags": record.get("flags").cloned().unwrap_or(Value::Null),
                            "score": result.get("score").cloned().unwrap_or(Value::Null),
                            "exact": result.get("exact") == Some(&Value::Bool(true)),
                        }),
                    );
                }
            }
        }

        let mut history: HashMap<i64, HashMap<String, Value>> = HashMap::new();
        {
            let pattern = format!("knowledge-trials:{pid}:%");
            let mut stmt = proj
                .prepare("SELECT key, value FROM settings WHERE key LIKE ?1")
                .ok()?;
            let mapped = stmt
                .query_map([pattern], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))
                .ok()?;
            for row in mapped {
                let (key, value_text) = row.ok()?;
                let kid: i64 = key.rsplit_once(':')?.1.parse().ok()?;
                let parsed: Value = serde_json::from_str(&value_text).ok()?;
                history.insert(kid, saved_trials(&parsed));
            }
        }

        let mut evidence: HashMap<i64, Vec<Value>> = HashMap::new();
        for (row, details) in examples {
            let saved = history.get(&row.knowledge_id);
            let mut attached: Vec<Value> = Vec::new();
            for key in &details.revisions {
                if let Some(trial) = trials.get(key) {
                    attached.push(trial.clone());
                } else if let Some(saved_trial) = saved.and_then(|s| s.get(key)) {
                    let mut obj = saved_trial.as_object()?.clone();
                    obj.insert("restored".into(), Value::Bool(true));
                    attached.push(Value::Object(obj));
                }
            }
            let mut fn_names: BTreeSet<String> = BTreeSet::new();
            for m in word_re.find_iter(&row.text) {
                if functions.contains(m.as_str()) {
                    fn_names.insert(m.as_str().to_string());
                }
            }
            for trial in &attached {
                if !trial.get("restored").and_then(Value::as_bool).unwrap_or(false) {
                    if let Some(name) = trial.get("function").and_then(Value::as_str) {
                        fn_names.insert(name.to_string());
                    }
                }
            }
            let agent = row.agent_id.and_then(|aid| names.get(&aid)).cloned();
            evidence.entry(row.knowledge_id).or_default().push(json!({
                "knowledge_id": row.knowledge_id,
                "text": row.text,
                "agent": agent,
                "revisions": details.revisions,
                "flags": details.flags,
                "trials": attached,
                "functions": fn_names.into_iter().collect::<Vec<_>>(),
            }));
        }

        let mut reviews: HashMap<i64, Value> = HashMap::new();
        {
            let pattern = format!("knowledge-review:{pid}:%");
            let mut stmt = proj
                .prepare("SELECT key, value FROM settings WHERE key LIKE ?1")
                .ok()?;
            let mapped = stmt
                .query_map([pattern], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))
                .ok()?;
            for row in mapped {
                let (key, value_text) = row.ok()?;
                let kid: i64 = key.rsplit_once(':')?.1.parse().ok()?;
                let parsed: Value = serde_json::from_str(&value_text).ok()?;
                reviews.insert(kid, parsed);
            }
        }

        let items: Vec<Value> = rows
            .into_iter()
            .map(|r| {
                let models: Vec<String> = support
                    .get(&r.id)
                    .map(|set| set.iter().cloned().collect())
                    .unwrap_or_default();
                let verification = reviews.get(&r.id).cloned().unwrap_or(Value::Null);
                let ev = evidence.remove(&r.id).unwrap_or_default();
                json!({
                    "id": r.id,
                    "text": r.text,
                    "status": r.status,
                    "t": r.created_at,
                    "topic": knowledge_topic(&r.text),
                    "models": models,
                    "verification": verification,
                    "evidence": ev,
                })
            })
            .collect();

        Some(json!({
            "auto": auto,
            "models_to_agree": MODELS_TO_AGREE,
            "items": items,
        }))
    }

    /// Exact match for `database_storage.history(net, slug, function, before, attempt)`.
    fn attempt_history(
        &self,
        slug: &str,
        function: &str,
        before: i64,
        attempt: Option<i64>,
    ) -> Option<Value> {
        let catalog = open_readonly(&self.catalog_path)?;
        let pid: i64 = catalog
            .query_row("SELECT id FROM projects WHERE slug=?1", [slug], |r| r.get(0))
            .ok()?;

        let proj_path = self.project_db_path(pid);
        let split_conn = if proj_path != self.catalog_path {
            Some(open_readonly(&proj_path)?)
        } else {
            None
        };
        let proj = split_conn.as_ref().unwrap_or(&catalog);

        let fid: i64 = proj
            .query_row(
                "SELECT id FROM functions WHERE project_id=?1 AND name=?2",
                rusqlite::params![pid, function],
                |r| r.get(0),
            )
            .ok()?;

        if let Some(attempt_id) = attempt {
            let (id, raw_source, source_hash, source_digest): (
                i64,
                Option<String>,
                Option<String>,
                Option<String>,
            ) = proj
                .query_row(
                    "SELECT id, source, source_hash, source_digest \
                     FROM main.attempts WHERE id=?1 AND function_id=?2",
                    rusqlite::params![attempt_id, fid],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
                )
                .ok()?;
            let source = if let Some(hash) = source_hash {
                let blob: Vec<u8> = proj
                    .query_row("SELECT payload FROM text_payloads WHERE hash=?1", [hash], |r| {
                        r.get(0)
                    })
                    .ok()?;
                Some(decompress_zlib_utf8(&blob)?)
            } else {
                raw_source
            };
            return Some(json!({
                "id": id,
                "source": source,
                "source_digest": source_digest,
            }));
        }

        let cutoff = if before == 0 { i64::MAX } else { before };
        struct AttemptRow {
            id: i64,
            score: Option<i64>,
            compiled: Option<i64>,
            created_at: Option<f64>,
            agent_id: Option<i64>,
            source_digest: Option<String>,
            source_available: i64,
        }
        let mut rows: Vec<AttemptRow> = Vec::new();
        {
            let mut stmt = proj
                .prepare(
                    "SELECT t.id, t.score, t.compiled, t.created_at, t.agent_id, \
                            COALESCE(t.source_digest, t.source_hash) AS source_digest, \
                            (t.source_hash IS NOT NULL OR t.source IS NOT NULL) AS source_available \
                     FROM main.attempts t \
                     WHERE t.function_id=?1 AND t.id<?2 \
                     ORDER BY t.id DESC LIMIT 101",
                )
                .ok()?;
            let mapped = stmt
                .query_map(rusqlite::params![fid, cutoff], |r| {
                    Ok(AttemptRow {
                        id: r.get(0)?,
                        score: r.get(1)?,
                        compiled: r.get(2)?,
                        created_at: r.get(3)?,
                        agent_id: r.get(4)?,
                        source_digest: r.get(5)?,
                        source_available: r.get(6)?,
                    })
                })
                .ok()?;
            for row in mapped {
                rows.push(row.ok()?);
            }
        }

        let names = if rows.is_empty() {
            HashMap::new()
        } else {
            load_agent_names(&catalog)?
        };

        let next_before = if rows.len() > 100 { Some(rows[99].id) } else { None };
        let attempts: Vec<Value> = rows
            .into_iter()
            .take(100)
            .map(|r| {
                let agent = r.agent_id.and_then(|aid| names.get(&aid)).cloned();
                json!({
                    "id": r.id,
                    "score": r.score,
                    "compiled": r.compiled,
                    "created_at": r.created_at,
                    "source_digest": r.source_digest,
                    "source_available": r.source_available,
                    "agent": agent,
                })
            })
            .collect();

        Some(json!({
            "attempts": attempts,
            "before": next_before,
        }))
    }

    /// Exact match for `reimport_history.history(net, slug, before, attempt)`.
    fn reimport_attempt_history(
        &self,
        slug: &str,
        before: i64,
        attempt: Option<i64>,
    ) -> Option<Value> {
        let catalog = open_readonly(&self.catalog_path)?;
        let pid: i64 = catalog
            .query_row("SELECT id FROM projects WHERE slug=?1", [slug], |r| r.get(0))
            .ok()?;

        let proj_path = self.project_db_path(pid);
        let split_conn = if proj_path != self.catalog_path {
            Some(open_readonly(&proj_path)?)
        } else {
            None
        };
        let proj = split_conn.as_ref().unwrap_or(&catalog);

        if let Some(attempt_id) = attempt {
            let (record_blob, record_sha256, context_sha256): (Vec<u8>, String, Option<String>) = proj
                .query_row(
                    "SELECT record, record_sha256, context_sha256 \
                     FROM reimport_attempt_history WHERE project_id=?1 AND id=?2",
                    rusqlite::params![pid, attempt_id],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
                )
                .ok()?;
            let raw_record = decompress_zlib_bytes(&record_blob)?;
            if sha256_hex(&raw_record) != record_sha256 {
                return None;
            }
            let record_val: Value = serde_json::from_slice(&raw_record).ok()?;
            let obj = record_val.as_object()?;
            let header = if let Some(ctx_sha) = context_sha256 {
                let header_blob: Vec<u8> = proj
                    .query_row(
                        "SELECT header FROM reimport_context_history \
                         WHERE project_id=?1 AND digest=?2",
                        rusqlite::params![pid, &ctx_sha],
                        |r| r.get(0),
                    )
                    .ok()?;
                let raw_header = decompress_zlib_bytes(&header_blob)?;
                if sha256_hex(&raw_header) != ctx_sha {
                    return None;
                }
                Value::String(String::from_utf8(raw_header).ok()?)
            } else {
                Value::Null
            };
            return Some(json!({
                "source": obj.get("source").cloned().unwrap_or(Value::Null),
                "header": header,
                "details": obj.get("archived_details").cloned().unwrap_or_else(|| json!({})),
            }));
        }

        let cutoff = if before == 0 { i64::MAX } else { before };
        struct ReimportRow {
            id: i64,
            function_name: String,
            rom_offset: Option<i64>,
            vram: Option<i64>,
            attempt_id: i64,
            archived_at: f64,
            score: Option<i64>,
            compiled: Option<i64>,
            kind: String,
            attempted_at: Option<f64>,
            agent_id: Option<i64>,
            source_available: i64,
        }
        let mut rows: Vec<ReimportRow> = Vec::new();
        {
            let mut stmt = proj
                .prepare(
                    "SELECT id, function_name, rom_offset, vram, attempt_id, archived_at, \
                            score, compiled, kind, attempted_at, agent_id, source_available \
                     FROM reimport_attempt_history \
                     WHERE project_id=?1 AND id<?2 \
                     ORDER BY id DESC LIMIT 101",
                )
                .ok()?;
            let mapped = stmt
                .query_map(rusqlite::params![pid, cutoff], |r| {
                    Ok(ReimportRow {
                        id: r.get(0)?,
                        function_name: r.get(1)?,
                        rom_offset: r.get(2)?,
                        vram: r.get(3)?,
                        attempt_id: r.get(4)?,
                        archived_at: r.get(5)?,
                        score: r.get(6)?,
                        compiled: r.get(7)?,
                        kind: r.get(8)?,
                        attempted_at: r.get(9)?,
                        agent_id: r.get(10)?,
                        source_available: r.get(11)?,
                    })
                })
                .ok()?;
            for row in mapped {
                rows.push(row.ok()?);
            }
        }

        let names = if rows.is_empty() {
            HashMap::new()
        } else {
            load_agent_names(&catalog)?
        };

        let next_before = if rows.len() > 100 { Some(rows[99].id) } else { None };
        let attempts: Vec<Value> = rows
            .into_iter()
            .take(100)
            .map(|r| {
                let agent = r.agent_id.and_then(|aid| names.get(&aid)).cloned();
                json!({
                    "id": r.id,
                    "function_name": r.function_name,
                    "rom_offset": r.rom_offset,
                    "vram": r.vram,
                    "attempt_id": r.attempt_id,
                    "archived_at": r.archived_at,
                    "score": r.score,
                    "compiled": r.compiled,
                    "kind": r.kind,
                    "attempted_at": r.attempted_at,
                    "source_available": r.source_available,
                    "agent": agent,
                })
            })
            .collect();

        Some(json!({
            "attempts": attempts,
            "before": next_before,
        }))
    }

    /// Exact match for `project_labels.projects(net)` (`/api/projects?brief=1`).
    ///
    /// Falls back to upstream (`None`) if any PS1/PS2 project has a serial-only name matching
    /// `config.rom.game_code`, so Python can resolve Redump titles via `playstation_titles`.
    fn projects_brief(&self) -> Option<Value> {
        let catalog = open_readonly(&self.catalog_path)?;
        let mut stmt = catalog
            .prepare("SELECT id, slug, name, config FROM projects ORDER BY id DESC")
            .ok()?;
        let rows = stmt
            .query_map([], |r| {
                Ok((
                    r.get::<_, i64>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, Option<String>>(2)?,
                    r.get::<_, String>(3)?,
                ))
            })
            .ok()?;

        let mut out: Vec<Value> = Vec::new();
        for row in rows {
            let (pid, cat_slug, cat_name, cat_cfg) = row.ok()?;
            let proj_path = self.project_db_path(pid);
            let (slug, name, cfg_text) = if proj_path != self.catalog_path {
                let split = open_readonly(&proj_path)?;
                split
                    .query_row(
                        "SELECT slug, name, config FROM projects WHERE id=?1",
                        [pid],
                        |r| {
                            Ok((
                                r.get::<_, String>(0)?,
                                r.get::<_, Option<String>>(1)?,
                                r.get::<_, String>(2)?,
                            ))
                        },
                    )
                    .ok()?
            } else {
                (cat_slug, cat_name, cat_cfg)
            };

            let cfg: Value = serde_json::from_str(&cfg_text).ok()?;
            let cfg_obj = cfg.as_object()?;
            let platform = cfg_obj
                .get("platform")
                .and_then(Value::as_str)
                .filter(|s| !s.is_empty())
                .unwrap_or_else(|| {
                    if cfg_obj.get("kind").and_then(Value::as_str) == Some("rom") {
                        "n64"
                    } else {
                        ""
                    }
                });
            if matches!(platform, "ps" | "psx" | "ps2") {
                if let Some(rom) = cfg_obj.get("rom") {
                    let rom_obj = rom.as_object()?;
                    if let Some(code) = rom_obj.get("game_code").and_then(Value::as_str) {
                        if !code.is_empty() && name.as_deref() == Some(code) {
                            return None;
                        }
                    }
                }
            }

            out.push(json!({
                "slug": slug,
                "name": name,
            }));
        }

        Some(Value::Array(out))
    }
}

fn load_agent_names(catalog: &Connection) -> Option<HashMap<i64, String>> {
    let mut names = HashMap::new();
    let mut stmt = catalog.prepare("SELECT id, name FROM agents").ok()?;
    let rows = stmt
        .query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?)))
        .ok()?;
    for row in rows {
        let (id, name) = row.ok()?;
        names.insert(id, name);
    }
    Some(names)
}

fn decompress_zlib_bytes(blob: &[u8]) -> Option<Vec<u8>> {
    let mut decoder = ZlibDecoder::new(blob);
    let mut raw = Vec::new();
    decoder.read_to_end(&mut raw).ok()?;
    Some(raw)
}

fn decompress_zlib_utf8(blob: &[u8]) -> Option<String> {
    let raw = decompress_zlib_bytes(blob)?;
    String::from_utf8(raw).ok()
}

fn sha256_hex(data: &[u8]) -> String {
    let digest = Sha256::digest(data);
    let mut out = String::with_capacity(digest.len() * 2);
    for b in digest {
        use std::fmt::Write;
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

fn is_truthy(val: Option<&Value>) -> bool {
    match val {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().is_some_and(|x| x != 0.0),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}

fn word_regex() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"[A-Za-z_]\w*").unwrap())
}

fn knowledge_topic(text: &str) -> &'static str {
    static TOPICS: OnceLock<Vec<(&'static str, Regex)>> = OnceLock::new();
    let list = TOPICS.get_or_init(|| {
        vec![
            (
                "Grouped copies",
                Regex::new(r"(?i)(?:struct|aggregate|record|word|vector).{0,35}(?:cop(?:y|ies)|assignment)|grouped (?:loads|stores)").unwrap(),
            ),
            (
                "Load width and indexing",
                Regex::new(r"(?i)\b(?:byte (?:offset|strid)|pointer scal|(?:lb|lbu|lh|lhu|lwc1)\b|halfword|typed (?:array|index))").unwrap(),
            ),
            (
                "Call signatures",
                Regex::new(r"(?i)\b(?:prototyp|pass(?:es|ing)? through|forward(?:s|ing)? (?:all |incoming )?arg)").unwrap(),
            ),
            (
                "Unsigned conversions",
                Regex::new(r"(?i)(?:float|double).{0,30}(?:to[ -](?:unsigned|u32)|conversion)|2\^31|unsigned (?:cast|conversion)").unwrap(),
            ),
            (
                "Compiler settings",
                Regex::new(r"(?i)-(?:f(?:no-)?(?:schedule|strength-reduce|fast-math)|g[0-3]?\b|O[0-4]\b)").unwrap(),
            ),
            (
                "Stack frames",
                Regex::new(r"(?i)\b(?:stack (?:slot|frame|space)|unused (?:automatic |local |volatile )?(?:array|aggregate|local))").unwrap(),
            ),
        ]
    });
    for (name, re) in list {
        if re.is_match(text) {
            return name;
        }
    }
    "Other techniques"
}

struct ExampleDetails {
    revisions: Vec<String>,
    flags: Vec<String>,
}

fn example_details(text: &str) -> ExampleDetails {
    static REV_RE: OnceLock<Regex> = OnceLock::new();
    static FLAG_RE: OnceLock<Regex> = OnceLock::new();
    let rev_re = REV_RE.get_or_init(|| {
        Regex::new(r"(?i)\b(?:revision|trial(?:_id)?|candidate)(?:\s+|=)`?([0-9a-f]{16,64})\b").unwrap()
    });
    let flag_re = FLAG_RE.get_or_init(|| {
        Regex::new(r"-(?:[OG][0-9]|g[0-3]?|(?:m|f)[\w=-]+)\b").unwrap()
    });

    let mut revisions = Vec::new();
    let mut seen_rev = HashSet::new();
    for cap in rev_re.captures_iter(text) {
        if let Some(m) = cap.get(1) {
            let s = m.as_str();
            if seen_rev.insert(s) {
                revisions.push(s.to_string());
            }
        }
    }

    let mut flags = Vec::new();
    let mut seen_flag = HashSet::new();
    for m in flag_re.find_iter(text) {
        if let Some(prev) = text[..m.start()].chars().next_back() {
            if prev.is_alphanumeric() || prev == '_' || prev == '-' {
                continue;
            }
        }
        let s = m.as_str();
        if seen_flag.insert(s) {
            flags.push(s.to_string());
        }
    }

    ExampleDetails { revisions, flags }
}

fn saved_trials(val: &Value) -> HashMap<String, Value> {
    let mut out = HashMap::new();
    let Some(rows) = val.as_array() else {
        return out;
    };
    for row in rows {
        let Some(obj) = row.as_object() else { continue };
        let Some(id) = obj.get("id").and_then(Value::as_str) else { continue };
        if id.len() != 20 || !id.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')) {
            continue;
        }
        let Some(function) = obj.get("function").and_then(Value::as_str) else { continue };
        let Some(compiler) = obj.get("compiler").and_then(Value::as_str) else { continue };
        let Some(flags) = obj.get("flags").and_then(Value::as_str) else { continue };
        let Some(exact) = obj.get("exact").and_then(Value::as_bool) else { continue };
        let score = match obj.get("score") {
            None | Some(Value::Null) => Value::Null,
            Some(Value::Number(n)) if n.is_i64() || n.is_u64() => Value::Number(n.clone()),
            _ => continue,
        };
        out.insert(
            id.to_string(),
            json!({
                "id": id,
                "function": function,
                "compiler": compiler,
                "flags": flags,
                "exact": exact,
                "score": score,
            }),
        );
    }
    out
}

fn open_readonly(path: &Path) -> Option<Connection> {
    if !path.is_file() {
        return None;
    }
    let flags = OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX;
    let conn = Connection::open_with_flags(path, flags).ok()?;
    conn.busy_timeout(Duration::from_millis(250)).ok()?;
    Some(conn)
}

fn query_param<'a>(pairs: &'a [(String, String)], name: &str) -> Option<&'a str> {
    pairs.iter().find(|(k, _)| k == name).map(|(_, v)| v.as_str())
}

fn token_of(user_agent: &str) -> &str {
    let Some((_, rest)) = user_agent.split_once(TOKEN_AGENT) else {
        return "";
    };
    rest.split_once(' ').map_or(rest, |(token, _)| token)
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0u8;
    for (&x, &y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::http::HeaderValue;
    use std::sync::atomic::{AtomicU64, Ordering};

    static COUNTER: AtomicU64 = AtomicU64::new(0);

    fn temp_dir(name: &str) -> PathBuf {
        let id = COUNTER.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!("decomp-window-db-{name}-{}-{id}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn init_db(path: &Path) -> Connection {
        let conn = Connection::open(path).unwrap();
        conn.execute_batch(
            "CREATE TABLE projects(id INTEGER PRIMARY KEY, slug TEXT, name TEXT, config TEXT DEFAULT '{}');
             CREATE TABLE agents(id INTEGER PRIMARY KEY, name TEXT);
             CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
             CREATE TABLE functions(id INTEGER PRIMARY KEY, project_id INTEGER, name TEXT, n_insns INTEGER,
                                    status TEXT, matched_agent_id INTEGER, matched_at REAL);
             CREATE TABLE attempts(id INTEGER PRIMARY KEY, function_id INTEGER, agent_id INTEGER,
                                   compiled INTEGER, score INTEGER, created_at REAL,
                                   source TEXT, source_hash TEXT, source_digest TEXT);
             CREATE TABLE text_payloads(hash TEXT PRIMARY KEY, payload BLOB NOT NULL, raw_bytes INTEGER NOT NULL);
             CREATE TABLE events(id INTEGER PRIMARY KEY, project_id INTEGER, agent_id INTEGER,
                                 kind TEXT, detail TEXT, created_at REAL);
             CREATE TABLE knowledge(id INTEGER PRIMARY KEY, project_id INTEGER, text TEXT,
                                    status TEXT, created_at REAL, decided_at REAL);
             CREATE TABLE knowledge_support(knowledge_id INTEGER, agent_id INTEGER, model TEXT, created_at REAL);
             CREATE TABLE knowledge_evidence(id INTEGER PRIMARY KEY, knowledge_id INTEGER, agent_id INTEGER,
                                             text TEXT, created_at REAL);
             CREATE TABLE compiler_trial_evidence(id TEXT PRIMARY KEY, project_id INTEGER, function_id INTEGER,
                                                  record TEXT);
             CREATE TABLE reimport_attempt_history(
               id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, function_name TEXT NOT NULL,
               rom_offset INTEGER, vram INTEGER, target_sha256 TEXT, attempt_id INTEGER NOT NULL,
               archived_at REAL NOT NULL, context_sha256 TEXT, score INTEGER, compiled INTEGER,
               attempted_at REAL, agent_id INTEGER, source_available INTEGER NOT NULL,
               record_sha256 TEXT NOT NULL, record BLOB NOT NULL,
               kind TEXT NOT NULL DEFAULT 'attempt');
             CREATE TABLE reimport_context_history(
               project_id INTEGER NOT NULL, digest TEXT NOT NULL, header BLOB NOT NULL,
               PRIMARY KEY(project_id, digest));",
        )
        .unwrap();
        conn
    }

    fn auth_headers(secret: &str) -> HeaderMap {
        let mut h = HeaderMap::new();
        h.insert(
            header::USER_AGENT,
            HeaderValue::from_str(&format!("Mozilla/5.0 decompdecomp-window/{secret} Safari")).unwrap(),
        );
        h
    }

    #[test]
    fn stats_matches_python_schema_and_auth() {
        let dir = temp_dir("stats");
        let db_path = dir.join("decomp.db");
        let conn = init_db(&db_path);
        let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_secs_f64();
        conn.execute("INSERT INTO projects(id, slug, name) VALUES(1, 'game', 'Game')", []).unwrap();
        conn.execute("INSERT INTO agents VALUES(10, 'alice')", []).unwrap();
        conn.execute("INSERT INTO agents VALUES(11, 'bob')", []).unwrap();
        conn.execute(
            "INSERT INTO functions VALUES(100, 1, 'f1', 10, 'matched', 10, ?1)",
            [now - 100.0],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO functions VALUES(101, 1, 'f2', 10, 'open', NULL, NULL)",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO attempts(id, function_id, agent_id, compiled, score, created_at) VALUES(1, 100, 10, 1, 200, ?1)",
            [now - 500.0],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO attempts(id, function_id, agent_id, compiled, score, created_at) VALUES(2, 100, 10, 1, 0, ?1)",
            [now - 100.0],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO events VALUES(1, 1, 11, 'readable', 'f1', ?1)",
            [now - 50.0],
        )
        .unwrap();
        drop(conn);

        let wdb = WindowDb::new(db_path, "secret123".into()).unwrap();
        let uri: Uri = "/api/stats?slug=game".parse().unwrap();

        // Wrong secret or Origin header falls back (None).
        assert!(wdb.answer(&Method::GET, &uri, &auth_headers("wrong")).is_none());
        let mut with_origin = auth_headers("secret123");
        with_origin.insert(header::ORIGIN, HeaderValue::from_static("http://127.0.0.1:6474"));
        assert!(wdb.answer(&Method::GET, &uri, &with_origin).is_none());
        assert!(wdb.answer(&Method::POST, &uri, &auth_headers("secret123")).is_none());

        let result = wdb.answer(&Method::GET, &uri, &auth_headers("secret123")).unwrap();
        assert_eq!(result["compiles_last_hour"], 2);
        assert_eq!(result["matches_per_hour"][23], 1);
        let agents = result["agents"].as_array().unwrap();
        assert_eq!(agents.len(), 2);
        assert_eq!(agents[0]["agent"], "alice");
        assert_eq!(agents[0]["compiles"], 2);
        assert_eq!(agents[0]["worked"], 1);
        assert_eq!(agents[0]["matched"], 1);
        assert_eq!(agents[0]["improved"], 1);
        assert_eq!(agents[0]["polished"], 0);
        assert_eq!(agents[1]["agent"], "bob");
        assert_eq!(agents[1]["polished"], 1);

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn events_after_filters_kinds_and_progress_judge() {
        let dir = temp_dir("events");
        let db_path = dir.join("decomp.db");
        let conn = init_db(&db_path);
        conn.execute("INSERT INTO projects(id, slug, name) VALUES(1, 'game', 'Game')", []).unwrap();
        conn.execute("INSERT INTO agents VALUES(10, 'alice')", []).unwrap();
        conn.execute("INSERT INTO agents VALUES(11, 'progress-judge.1')", []).unwrap();
        conn.execute("INSERT INTO events VALUES(1, 1, 10, 'claim', 'f1', 100.0)", []).unwrap();
        conn.execute("INSERT INTO events VALUES(2, 1, 10, 'match', 'f1', 101.0)", []).unwrap();
        conn.execute("INSERT INTO events VALUES(3, 1, 11, 'match', 'f2', 102.0)", []).unwrap();
        drop(conn);

        let wdb = WindowDb::new(db_path.clone(), "s".into()).unwrap();
        let headers = auth_headers("s");

        // No `after` returns empty events + latest id.
        let initial = wdb.answer(&Method::GET, &"/api/events".parse().unwrap(), &headers).unwrap();
        assert_eq!(initial, json!({"last": 3, "events": []}));

        // `after=0` returns only notable non-progress-judge events.
        let feed = wdb.answer(&Method::GET, &"/api/events?after=0".parse().unwrap(), &headers).unwrap();
        assert_eq!(feed["last"], 3);
        let events = feed["events"].as_array().unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(events[0]["id"], 2);
        assert_eq!(events[0]["agent"], "alice");
        assert_eq!(events[0]["slug"], "game");

        // `recent=1` falls back to upstream.
        assert!(wdb.answer(&Method::GET, &"/api/events?recent=1".parse().unwrap(), &headers).is_none());

        // When `activity-index-ready` is set, falls back to upstream.
        let conn = Connection::open(&db_path).unwrap();
        conn.execute("INSERT INTO settings VALUES('activity-index-ready', '1')", []).unwrap();
        drop(conn);
        assert!(wdb.answer(&Method::GET, &"/api/events?after=0".parse().unwrap(), &headers).is_none());

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn knowledge_matches_python_schema() {
        let dir = temp_dir("knowledge");
        let db_path = dir.join("decomp.db");
        let conn = init_db(&db_path);
        conn.execute(
            "INSERT INTO projects(id, slug, name, config) VALUES(1, 'game', 'Game', '{\"knowledge_auto\": true}')",
            [],
        )
        .unwrap();
        conn.execute("INSERT INTO agents VALUES(10, 'alice')", []).unwrap();
        conn.execute("INSERT INTO functions VALUES(100, 1, 'func_a', 10, 'open', NULL, NULL)", []).unwrap();
        conn.execute("INSERT INTO functions VALUES(101, 1, 'func_b', 10, 'open', NULL, NULL)", []).unwrap();
        conn.execute(
            "INSERT INTO knowledge VALUES(1, 1, 'Use struct copy for grouped loads.', 'accepted', 100.0, 101.0)",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO knowledge VALUES(2, 1, 'Rejected rule', 'rejected', 102.0, 103.0)",
            [],
        )
        .unwrap();
        conn.execute("INSERT INTO knowledge_support VALUES(1, 10, 'gpt-5', 100.0)", []).unwrap();
        conn.execute("INSERT INTO knowledge_support VALUES(1, 10, 'claude-opus', 101.0)", []).unwrap();
        conn.execute(
            "INSERT INTO knowledge_evidence VALUES(1, 1, 10, 'Verified in func_a with -O2 and trial 0123456789abcdef0123', 100.0)",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO compiler_trial_evidence VALUES('0123456789abcdef0123', 1, 101, '{\"compiler\":\"gcc\",\"flags\":\"-O2\",\"result\":{\"score\":0,\"exact\":true}}')",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO settings VALUES('knowledge-review:1:1', '{\"model\":\"gemini\",\"agent\":\"bob\"}')",
            [],
        )
        .unwrap();
        drop(conn);

        let wdb = WindowDb::new(db_path, "sec".into()).unwrap();
        let headers = auth_headers("sec");
        let result = wdb
            .answer(&Method::GET, &"/api/knowledge?slug=game".parse().unwrap(), &headers)
            .unwrap();
        assert_eq!(result["auto"], true);
        assert_eq!(result["models_to_agree"], 2);
        let items = result["items"].as_array().unwrap();
        assert_eq!(items.len(), 1);
        assert_eq!(items[0]["id"], 1);
        assert_eq!(items[0]["topic"], "Grouped copies");
        assert_eq!(items[0]["models"], json!(["claude-opus", "gpt-5"]));
        assert_eq!(items[0]["verification"], json!({"model": "gemini", "agent": "bob"}));
        let ev = items[0]["evidence"].as_array().unwrap();
        assert_eq!(ev.len(), 1);
        assert_eq!(ev[0]["agent"], "alice");
        assert_eq!(ev[0]["flags"], json!(["-O2"]));
        assert_eq!(ev[0]["revisions"], json!(["0123456789abcdef0123"]));
        assert_eq!(ev[0]["functions"], json!(["func_a", "func_b"]));
        assert_eq!(ev[0]["trials"][0]["exact"], true);

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn attempt_history_paginates_and_decompresses_payloads() {
        use flate2::{write::ZlibEncoder, Compression};
        use std::io::Write;

        let dir = temp_dir("attempt-history");
        let db_path = dir.join("decomp.db");
        let conn = init_db(&db_path);
        conn.execute("INSERT INTO projects(id, slug, name) VALUES(1, 'game', 'Game')", []).unwrap();
        conn.execute("INSERT INTO agents VALUES(10, 'alice')", []).unwrap();
        conn.execute("INSERT INTO functions VALUES(100, 1, 'f1', 10, 'open', NULL, NULL)", []).unwrap();

        let src = "int f1(void) { return 42; }";
        let mut enc = ZlibEncoder::new(Vec::new(), Compression::default());
        enc.write_all(src.as_bytes()).unwrap();
        let blob = enc.finish().unwrap();
        conn.execute(
            "INSERT INTO text_payloads VALUES('deadbeef', ?1, ?2)",
            rusqlite::params![blob, src.len() as i64],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO attempts(id, function_id, agent_id, compiled, score, created_at, source, source_hash, source_digest) \
             VALUES(1, 100, 10, 1, 50, 100.0, 'int f1(void){return 1;}', NULL, 'd1')",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO attempts(id, function_id, agent_id, compiled, score, created_at, source, source_hash, source_digest) \
             VALUES(2, 100, 10, 1, 0, 101.0, NULL, 'deadbeef', 'deadbeef')",
            [],
        )
        .unwrap();
        drop(conn);

        let wdb = WindowDb::new(db_path, "sec".into()).unwrap();
        let headers = auth_headers("sec");

        let list = wdb
            .answer(
                &Method::GET,
                &"/api/attempt-history?slug=game&function=f1".parse().unwrap(),
                &headers,
            )
            .unwrap();
        assert_eq!(list["before"], Value::Null);
        let attempts = list["attempts"].as_array().unwrap();
        assert_eq!(attempts.len(), 2);
        assert_eq!(attempts[0]["id"], 2);
        assert_eq!(attempts[0]["agent"], "alice");
        assert_eq!(attempts[0]["source_available"], 1);
        assert_eq!(attempts[0]["source_digest"], "deadbeef");
        assert_eq!(attempts[1]["id"], 1);

        let before = wdb
            .answer(
                &Method::GET,
                &"/api/attempt-history?slug=game&function=f1&before=2".parse().unwrap(),
                &headers,
            )
            .unwrap();
        assert_eq!(before["attempts"].as_array().unwrap().len(), 1);
        assert_eq!(before["attempts"][0]["id"], 1);

        let single = wdb
            .answer(
                &Method::GET,
                &"/api/attempt-history?slug=game&function=f1&attempt=2".parse().unwrap(),
                &headers,
            )
            .unwrap();
        assert_eq!(single, json!({"id": 2, "source": src, "source_digest": "deadbeef"}));

        // Invalid `before` or unknown function falls back cleanly (None).
        assert!(wdb
            .answer(
                &Method::GET,
                &"/api/attempt-history?slug=game&function=f1&before=bad".parse().unwrap(),
                &headers,
            )
            .is_none());
        assert!(wdb
            .answer(
                &Method::GET,
                &"/api/attempt-history?slug=game&function=missing".parse().unwrap(),
                &headers,
            )
            .is_none());

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn reimport_attempt_history_paginates_verifies_checksums_and_reads_split_db() {
        use flate2::{write::ZlibEncoder, Compression};
        use std::io::Write;

        let compress = |bytes: &[u8]| -> Vec<u8> {
            let mut enc = ZlibEncoder::new(Vec::new(), Compression::default());
            enc.write_all(bytes).unwrap();
            enc.finish().unwrap()
        };

        let dir = temp_dir("reimport-history");
        let db_path = dir.join("decomp.db");
        let conn = init_db(&db_path);
        conn.execute("INSERT INTO projects(id, slug, name) VALUES(1, 'game', 'Game')", []).unwrap();
        conn.execute("INSERT INTO projects(id, slug, name) VALUES(2, 'other', 'Other')", []).unwrap();
        conn.execute("INSERT INTO agents VALUES(10, 'alice')", []).unwrap();
        drop(conn);

        // Place project 1's reimport history in a split project database.
        let split_dir = dir.join("project-databases");
        std::fs::create_dir_all(&split_dir).unwrap();
        let split_conn = init_db(&split_dir.join("1.sqlite3"));
        let header_bytes = b"typedef unsigned int u32;";
        let header_sha = sha256_hex(header_bytes);
        split_conn
            .execute(
                "INSERT INTO reimport_context_history(project_id, digest, header) VALUES(1, ?1, ?2)",
                rusqlite::params![&header_sha, compress(header_bytes)],
            )
            .unwrap();

        let rec1 = br#"{"source":"int f1(void){return 1;}","archived_details":{"attempt_hints":{"summary":"hint"}}}"#;
        let rec1_sha = sha256_hex(rec1);
        split_conn
            .execute(
                "INSERT INTO reimport_attempt_history(\
                    id, project_id, function_name, rom_offset, vram, target_sha256, attempt_id, \
                    archived_at, context_sha256, score, compiled, attempted_at, agent_id, \
                    source_available, record_sha256, record, kind) \
                 VALUES(1, 1, 'f1', 256, 2147487744, 't1', 11, 1234.0, ?1, 12, 1, 100.0, 10, 1, ?2, ?3, 'attempt')",
                rusqlite::params![&header_sha, &rec1_sha, compress(rec1)],
            )
            .unwrap();

        let rec2 = br#"{"source":null,"archived_details":{"repair_examples":[{"id":4}]}}"#;
        let rec2_sha = sha256_hex(rec2);
        split_conn
            .execute(
                "INSERT INTO reimport_attempt_history(\
                    id, project_id, function_name, rom_offset, vram, target_sha256, attempt_id, \
                    archived_at, context_sha256, score, compiled, attempted_at, agent_id, \
                    source_available, record_sha256, record, kind) \
                 VALUES(2, 1, 'removed', 512, 2147488000, 't2', 0, 1235.0, NULL, NULL, NULL, 1235.0, NULL, 0, ?1, ?2, 'repair_evidence')",
                rusqlite::params![&rec2_sha, compress(rec2)],
            )
            .unwrap();
        drop(split_conn);

        let wdb = WindowDb::new(db_path.clone(), "sec".into()).unwrap();
        let headers = auth_headers("sec");

        let list = wdb
            .answer(
                &Method::GET,
                &"/api/reimport-attempt-history?slug=game".parse().unwrap(),
                &headers,
            )
            .unwrap();
        assert_eq!(list["before"], Value::Null);
        let attempts = list["attempts"].as_array().unwrap();
        assert_eq!(attempts.len(), 2);
        assert_eq!(attempts[0]["id"], 2);
        assert_eq!(attempts[0]["function_name"], "removed");
        assert_eq!(attempts[0]["kind"], "repair_evidence");
        assert_eq!(attempts[0]["agent"], Value::Null);
        assert!(attempts[0].get("agent_id").is_none());
        assert_eq!(attempts[1]["id"], 1);
        assert_eq!(attempts[1]["agent"], "alice");
        assert_eq!(attempts[1]["score"], 12);

        let paged = wdb
            .answer(
                &Method::GET,
                &"/api/reimport-attempt-history?slug=game&before=2".parse().unwrap(),
                &headers,
            )
            .unwrap();
        assert_eq!(paged["attempts"].as_array().unwrap().len(), 1);
        assert_eq!(paged["attempts"][0]["id"], 1);

        let detail1 = wdb
            .answer(
                &Method::GET,
                &"/api/reimport-attempt-history?slug=game&attempt=1".parse().unwrap(),
                &headers,
            )
            .unwrap();
        assert_eq!(
            detail1,
            json!({
                "source": "int f1(void){return 1;}",
                "header": "typedef unsigned int u32;",
                "details": {"attempt_hints": {"summary": "hint"}},
            })
        );

        let detail2 = wdb
            .answer(
                &Method::GET,
                &"/api/reimport-attempt-history?slug=game&attempt=2".parse().unwrap(),
                &headers,
            )
            .unwrap();
        assert_eq!(
            detail2,
            json!({
                "source": Value::Null,
                "header": Value::Null,
                "details": {"repair_examples": [{"id": 4}]},
            })
        );

        // Wrong project or checksum mismatch falls back cleanly (None).
        assert!(wdb
            .answer(
                &Method::GET,
                &"/api/reimport-attempt-history?slug=other&attempt=1".parse().unwrap(),
                &headers,
            )
            .is_none());
        let split_conn = Connection::open(split_dir.join("1.sqlite3")).unwrap();
        split_conn
            .execute(
                "UPDATE reimport_attempt_history SET record=?1 WHERE id=1",
                [compress(b"{}")],
            )
            .unwrap();
        drop(split_conn);
        assert!(wdb
            .answer(
                &Method::GET,
                &"/api/reimport-attempt-history?slug=game&attempt=1".parse().unwrap(),
                &headers,
            )
            .is_none());

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn projects_brief_reads_split_dbs_and_falls_back_on_serial_only_ps_titles() {
        let dir = temp_dir("projects-brief");
        let db_path = dir.join("decomp.db");
        let conn = init_db(&db_path);
        conn.execute(
            "INSERT INTO projects(id, slug, name, config) VALUES(1, 'n64-game', 'Super N64', '{\"kind\":\"rom\"}')",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO projects(id, slug, name, config) VALUES(2, 'ps1-named', 'Named PS1', '{\"platform\":\"ps\",\"rom\":{\"game_code\":\"SLUS-00001\"}}')",
            [],
        )
        .unwrap();
        conn.execute(
            "INSERT INTO projects(id, slug, name, config) VALUES(3, 'split-game', 'Old Catalog Name', '{\"platform\":\"gba\"}')",
            [],
        )
        .unwrap();
        drop(conn);

        let split_dir = dir.join("project-databases");
        std::fs::create_dir_all(&split_dir).unwrap();
        let split_conn = init_db(&split_dir.join("3.sqlite3"));
        split_conn
            .execute(
                "INSERT INTO projects(id, slug, name, config) VALUES(3, 'split-game', 'Split GBA Name', '{\"platform\":\"gba\"}')",
                [],
            )
            .unwrap();
        drop(split_conn);

        let wdb = WindowDb::new(db_path.clone(), "sec".into()).unwrap();
        let headers = auth_headers("sec");

        // Non-brief or wrong brief value falls back cleanly (None).
        assert!(wdb.answer(&Method::GET, &"/api/projects".parse().unwrap(), &headers).is_none());
        assert!(wdb.answer(&Method::GET, &"/api/projects?brief=10".parse().unwrap(), &headers).is_none());
        assert!(wdb.answer(&Method::GET, &"/api/projects?since=abc".parse().unwrap(), &headers).is_none());
        assert!(wdb.answer(&Method::GET, &"/api/projects?brief=1".parse().unwrap(), &auth_headers("wrong")).is_none());

        let result = wdb
            .answer(&Method::GET, &"/api/projects?brief=1".parse().unwrap(), &headers)
            .unwrap();
        assert_eq!(
            result,
            json!([
                {"slug": "split-game", "name": "Split GBA Name"},
                {"slug": "ps1-named", "name": "Named PS1"},
                {"slug": "n64-game", "name": "Super N64"},
            ])
        );

        // Serial-only PS2 project (`name == rom.game_code`) falls back cleanly to Python for Redump lookup.
        let conn = Connection::open(&db_path).unwrap();
        conn.execute(
            "INSERT INTO projects(id, slug, name, config) VALUES(4, 'ps2-serial', 'SLUS-20001', '{\"platform\":\"ps2\",\"rom\":{\"game_code\":\"SLUS-20001\"}}')",
            [],
        )
        .unwrap();
        drop(conn);
        assert!(wdb.answer(&Method::GET, &"/api/projects?brief=1".parse().unwrap(), &headers).is_none());

        let _ = std::fs::remove_dir_all(&dir);
    }
}
