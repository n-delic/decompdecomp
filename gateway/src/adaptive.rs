//! The adaptive repair weights (src/decompnet/app/adaptive_repairs.py, `factors` before `repair_promotion.cap`), held in the lane
//! process for a whole Deep Permuter pass instead of re-read from SQLite and re-weighted in Python before every batch of candidates:
//! in a measured pass that Python cost the lanes about 285 CPU seconds.
//!
//! The outcome tables (`repair_policy`, `repair_policy_setups`) of a database are read once, when they are first asked about, and again
//! at most every `RELOAD` (other processes' trials show up then); the outcomes the app records in between are added as they are sent
//! (`record`), so a weight counts them as Python's pending counters do. A reload drops what was added: by then it is in the table, or
//! (counted but not yet flushed) it arrives with the next reload, as it does for Python's own snapshot of a deep turn.
//! The math is a port of the Python, operation for operation, so the factors are the same floats (tests/test_adaptive_rust.py).
use serde_json::{json, Map, Value};
use std::collections::{HashMap, HashSet};
use std::sync::Mutex;
use std::time::{Duration, Instant};

const MIN_TRIALS: i64 = 32;
const EARLY_MATCHES: i64 = 1;
const EARLY_MAX_FACTOR: f64 = 2.0;
const POOLED_MAX_FACTOR: f64 = 2.0;
const BORROWED_MAX_FACTOR: f64 = 1.5;
const MIN_FACTOR: f64 = 0.25;
const MAX_FACTOR: f64 = 4.0;
/// How long a read of the tables serves before it is read again (Python's borrowed weights keep theirs as long).
const RELOAD: Duration = Duration::from_secs(600);

/// `attempted, improved, matched, failed, elapsed_ms`, as `POLICY_COLUMNS`.
#[derive(Clone, Copy, Default, Debug, PartialEq)]
pub struct Counts([i64; 5]);

impl Counts {
    fn add(&mut self, other: &Counts) {
        for (a, b) in self.0.iter_mut().zip(other.0) {
            *a += b;
        }
    }
    fn attempted(&self) -> i64 { self.0[0] }
    fn improved(&self) -> i64 { self.0[1] }
    fn matched(&self) -> i64 { self.0[2] }
    fn elapsed(&self) -> i64 { self.0[4] }
}

type Families = HashMap<String, Counts>;

/// One database's tables: counts by profile, focus and family, and each setup's processor.
#[derive(Default)]
pub struct Tables {
    policy: HashMap<String, HashMap<String, Families>>,
    setups: HashMap<String, String>,
    read_at: Option<Instant>,
}

impl Tables {
    pub fn load(path: &str) -> Tables {
        let mut tables = Tables { read_at: Some(Instant::now()), ..Tables::default() };
        let flags = rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY | rusqlite::OpenFlags::SQLITE_OPEN_NO_MUTEX;
        let Ok(conn) = rusqlite::Connection::open_with_flags(path, flags) else { return tables };
        let _ = conn.busy_timeout(Duration::from_secs(5));
        if let Ok(mut query) = conn.prepare("SELECT profile,focus,family,attempted,improved,matched,failed,elapsed_ms FROM repair_policy") {
            let rows = query.query_map([], |row| {
                Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?, row.get::<_, String>(2)?,
                    Counts([row.get(3)?, row.get(4)?, row.get(5)?, row.get(6)?, row.get(7)?])))
            });
            if let Ok(rows) = rows {
                for (profile, focus, family, counts) in rows.flatten() {
                    tables.add(&profile, &focus, &family, &counts);
                }
            }
        }
        if let Ok(mut query) = conn.prepare("SELECT profile,processor FROM repair_policy_setups") {
            if let Ok(rows) = query.query_map([], |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))) {
                tables.setups.extend(rows.flatten());
            }
        }
        tables
    }

    pub fn add(&mut self, profile: &str, focus: &str, family: &str, counts: &Counts) {
        self.policy.entry(profile.to_string()).or_default().entry(focus.to_string()).or_default()
            .entry(family.to_string()).or_default().add(counts);
    }

    /// `policy_rows`: this profile and focus's families.
    fn own(&self, profile: &str, focus: &str) -> Vec<(String, Counts)> {
        self.policy.get(profile).and_then(|focuses| focuses.get(focus))
            .map(|families| families.iter().map(|(f, c)| (f.clone(), *c)).collect()).unwrap_or_default()
    }

    /// `pooled_rows`: summed over the profile's other mismatch kinds (never a `kind@shape` key), all-zero families left out.
    fn pooled(&self, profile: &str, focus: &str) -> Vec<(String, Counts)> {
        let mut total: Families = HashMap::new();
        if let Some(focuses) = self.policy.get(profile) {
            for (kind, families) in focuses {
                if kind.contains('@') || kind == focus {
                    continue;
                }
                for (family, counts) in families {
                    total.entry(family.clone()).or_default().add(counts);
                }
            }
        }
        total.into_iter().filter(|(_, c)| c.0.iter().any(|&v| v != 0)).collect()
    }

    /// `borrowed_weights`' rows: this focus summed over the other setups on this setup's processor.
    fn borrowed(&self, profile: &str, focus: &str) -> Vec<(String, Counts)> {
        let Some(processor) = self.setups.get(profile) else { return Vec::new() };
        let mut total: Families = HashMap::new();
        for (other, families) in &self.policy {
            if other == profile || self.setups.get(other) != Some(processor) {
                continue;
            }
            for (family, counts) in families.get(focus).into_iter().flatten() {
                total.entry(family.clone()).or_default().add(counts);
            }
        }
        total.into_iter().collect()
    }

    /// `factors(net, key, focus)` before `repair_promotion.cap` (which reads reviewed promotions and stays in Python).
    pub fn factors(&self, profile: &str, focus: &str) -> HashMap<String, f64> {
        let mut result = weights(&self.own(profile, focus), MAX_FACTOR);
        if !focus.contains('@') {
            let pooled = weights(&self.pooled(profile, focus), POOLED_MAX_FACTOR);
            for (family, factor) in &pooled {
                if !result.contains_key(family) && *factor > 1.0 {
                    result.insert(family.clone(), factor.min(POOLED_MAX_FACTOR));
                }
            }
            for (family, factor) in weights(&self.borrowed(profile, focus), BORROWED_MAX_FACTOR) {
                if !result.contains_key(&family) && !pooled.contains_key(&family) && factor > 1.0 {
                    result.insert(family, factor.min(BORROWED_MAX_FACTOR));
                }
            }
        }
        result
    }
}

/// Python's `min(a, b)`/`max(a, b)` on numbers (the first when they tie, which for these floats is the same value).
fn pmin(a: f64, b: f64) -> f64 { if b < a { b } else { a } }
fn pmax(a: f64, b: f64) -> f64 { if b > a { b } else { a } }

/// `_weight`.
fn weight(row: &Counts, typical: Option<f64>, ceiling: f64) -> Option<f64> {
    let early = row.attempted() < MIN_TRIALS;
    if early && row.matched() < EARLY_MATCHES {
        return None;
    }
    let rate = (row.improved() + 3 * row.matched() + 1) as f64 / (row.attempted() + MIN_TRIALS) as f64;
    let elapsed = row.elapsed() as f64 / row.attempted() as f64;
    let speed = match typical {
        Some(typical) if typical != 0.0 && elapsed > 0.0 => pmax(0.5, pmin(2.0, (typical / elapsed).sqrt())),
        _ => 1.0,
    };
    let prior_ms = match typical { Some(typical) if typical != 0.0 => MIN_TRIALS as f64 * typical, _ => 0.0 };
    let exact_rate = if row.elapsed() > 0 && prior_ms != 0.0 { Some((row.matched() + 1) as f64 / (row.elapsed() as f64 + prior_ms)) } else { None };
    let reference = if prior_ms != 0.0 { Some(1.0 / prior_ms) } else { None };
    let throughput = match (exact_rate, reference) {
        (Some(rate), Some(reference)) if rate != 0.0 && reference != 0.0 => (rate / reference).sqrt(),
        _ => 1.0,
    };
    let factor = pmin(2.0, (rate * MIN_TRIALS as f64).sqrt()) * speed * pmax(0.5, pmin(2.0, throughput));
    Some(pmax(MIN_FACTOR, pmin(if early { EARLY_MAX_FACTOR } else { ceiling }, factor)))
}

/// `_typical`: `statistics.median` of the measured rows' time per trial.
fn typical(rows: &[(String, Counts)]) -> Option<f64> {
    let mut times: Vec<f64> = rows.iter().filter(|(_, r)| r.attempted() >= MIN_TRIALS && r.elapsed() > 0)
        .map(|(_, r)| r.elapsed() as f64 / r.attempted() as f64).collect();
    if times.is_empty() {
        return None;
    }
    times.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let n = times.len();
    Some(if n % 2 == 1 { times[n / 2] } else { (times[n / 2 - 1] + times[n / 2]) / 2.0 })
}

/// `_credited`: each part of a combination (`a+b`) with the combination's trials added to its own counts.
fn credited(rows: &[(String, Counts)]) -> Vec<(String, Counts)> {
    let own: HashMap<&str, &Counts> = rows.iter().map(|(f, c)| (f.as_str(), c)).collect();
    let mut totals: HashMap<String, Counts> = HashMap::new();
    for (family, counts) in rows {
        if !family.contains('+') {
            continue;
        }
        let parts: HashSet<&str> = family.split('+').collect();
        for part in parts {
            totals.entry(part.to_string()).or_insert_with(|| own.get(part).map(|c| **c).unwrap_or_default()).add(counts);
        }
    }
    totals.into_iter().collect()
}

/// `_weights`.
fn weights(rows: &[(String, Counts)], ceiling: f64) -> HashMap<String, f64> {
    let typical = typical(rows);
    let mut result = HashMap::new();
    for (family, row) in rows {
        if let Some(factor) = weight(row, typical, ceiling) {
            result.insert(family.clone(), factor);
        }
    }
    for (family, row) in credited(rows) {
        if let Some(factor) = weight(&row, typical, ceiling) {
            if factor > result.get(&family).copied().unwrap_or(1.0) {
                result.insert(family, factor);
            }
        }
    }
    result
}

/// Every database the lane process was asked about.
#[derive(Default)]
pub struct Store {
    tables: Mutex<HashMap<String, Tables>>,
}

impl Store {
    fn with<T>(&self, db: &str, run: impl FnOnce(&mut Tables) -> T) -> T {
        let mut guard = self.tables.lock().unwrap();
        let stale = guard.get(db).and_then(|t| t.read_at).is_none_or(|at| at.elapsed() >= RELOAD);
        if stale {
            guard.insert(db.to_string(), Tables::load(db));
        }
        run(guard.get_mut(db).unwrap())
    }

    /// `{"cmd":"adaptive_record","db":..,"profile":..,"focus":..,"family":..,"counts":[5 integers]}`: no answer.
    pub fn record(&self, command: &Value) {
        let text = |key: &str| command[key].as_str().map(str::to_string);
        let (Some(db), Some(profile), Some(focus), Some(family)) = (text("db"), text("profile"), text("focus"), text("family")) else { return };
        let Some(items) = command["counts"].as_array().filter(|items| items.len() == 5) else { return };
        let mut counts = Counts::default();
        for (slot, item) in counts.0.iter_mut().zip(items) {
            *slot = item.as_i64().unwrap_or(0);
        }
        self.with(&db, |tables| tables.add(&profile, &focus, &family, &counts));
    }

    /// `{"cmd":"weights","ident":N,"db":..,"profile":..,"focus":..}` answered with `{"type":"weights","ident":N,"factors":{..}}`.
    pub fn answer(&self, command: &Value) -> Value {
        let ident = command["ident"].as_u64().unwrap_or(0);
        let (Some(db), Some(profile), Some(focus)) = (command["db"].as_str(), command["profile"].as_str(), command["focus"].as_str()) else {
            return json!({"type": "weights", "ident": ident, "error": "a weights request needs db, profile and focus"});
        };
        let factors: Map<String, Value> = self.with(db, |tables| tables.factors(profile, focus))
            .into_iter().map(|(family, factor)| (family, json!(factor))).collect();
        json!({"type": "weights", "ident": ident, "factors": factors})
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn counts(attempted: i64, improved: i64, matched: i64, elapsed: i64) -> Counts {
        Counts([attempted, improved, matched, 0, elapsed])
    }

    #[test]
    fn sparse_history_has_no_weight_and_a_measured_win_leads() {
        let mut tables = Tables::default();
        tables.add("p", "register", "bad", &counts(31, 0, 0, 0));
        assert!(tables.factors("p", "register").is_empty());
        tables.add("p", "control", "useful", &counts(32, 32, 32, 320));
        let factors = tables.factors("p", "control");
        assert!(factors["useful"] > 1.0 && factors["useful"] <= 4.0);
    }

    #[test]
    fn pooled_and_borrowed_evidence_only_bring_a_family_forward() {
        let mut tables = Tables::default();
        tables.add("p", "call", "good", &counts(40, 30, 10, 400));
        tables.add("p", "call", "poor", &counts(400, 0, 0, 4000));
        let factors = tables.factors("p", "register");
        assert!(factors["good"] > 1.0 && factors["good"] <= POOLED_MAX_FACTOR);
        assert!(!factors.contains_key("poor"));
        tables.setups.insert("p".into(), "mips:big".into());
        tables.setups.insert("q".into(), "mips:big".into());
        tables.add("q", "register", "other", &counts(40, 30, 10, 400));
        assert!(tables.factors("p", "register")["other"] <= BORROWED_MAX_FACTOR);
        assert!(!tables.factors("p", "register@call").contains_key("other"));
    }

    #[test]
    fn a_missing_database_answers_no_weights() {
        let store = Store::default();
        let reply = store.answer(&json!({"ident": 3, "db": "/nonexistent/x.db", "profile": "p", "focus": "f"}));
        assert_eq!(reply["factors"], json!({}));
        store.record(&json!({"db": "/nonexistent/x.db", "profile": "p", "focus": "f", "family": "a", "counts": [32, 32, 32, 0, 320]}));
        let reply = store.answer(&json!({"ident": 4, "db": "/nonexistent/x.db", "profile": "p", "focus": "f"}));
        assert!(reply["factors"]["a"].as_f64().unwrap() > 1.0);
    }
}
