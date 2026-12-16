//! Picking which functions get an inferred name (`name-candidates` subcommand).
//!
//! Mirrors `decompnet.app.name_candidates.select_python`, shared by the full pass's two naming
//! steps (`Twins.reuse_names`: exact verified donors in other games; `sdk_names._rename_functions`:
//! SDK signatures). A target is named only when exactly one name is offered for it, that name is
//! not already taken, the function is not claimed, and no other target is offered the same name.
//! Python keeps the checks that need its name rules (`generated`, builtins) and does the renames.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{HashMap, HashSet};
use std::io::{self, Read};

#[derive(Deserialize)]
struct Donor {
    key: String,
    name: String,
    #[serde(default)]
    provenance: Value,
}

#[derive(Deserialize)]
struct Target {
    id: i64,
    #[serde(default)]
    key: Option<String>,
    /// Names offered for this target directly (SDK hints); otherwise the donors of its key.
    #[serde(default)]
    names: Option<Vec<String>>,
    #[serde(default)]
    provenance: Value,
    #[serde(default)]
    skip: bool,
}

#[derive(Deserialize)]
pub struct Request {
    #[serde(default)]
    donors: Vec<Donor>,
    targets: Vec<Target>,
    #[serde(default)]
    taken: Vec<String>,
    #[serde(default)]
    claimed: Vec<i64>,
    /// Keys a target's own fingerprint must occur exactly once among (empty: no such check).
    #[serde(default)]
    unique_keys: Vec<String>,
    limit: usize,
}

#[derive(Serialize, Debug, PartialEq)]
pub struct Candidate {
    id: i64,
    name: String,
    provenance: Value,
}

#[derive(Serialize)]
struct Response {
    candidates: Vec<Candidate>,
}

pub fn select(req: Request) -> Vec<Candidate> {
    // Per key, distinct names in first-seen order, each with its first donor's provenance.
    let mut choices: HashMap<&str, Vec<(&str, &Value)>> = HashMap::new();
    for d in &req.donors {
        let names = choices.entry(d.key.as_str()).or_default();
        if !names.iter().any(|(n, _)| *n == d.name) {
            names.push((d.name.as_str(), &d.provenance));
        }
    }
    let taken: HashSet<&str> = req.taken.iter().map(String::as_str).collect();
    let claimed: HashSet<i64> = req.claimed.iter().copied().collect();
    let check_unique = !req.unique_keys.is_empty();
    let mut multiplicity: HashMap<&str, usize> = HashMap::new();
    for k in &req.unique_keys {
        *multiplicity.entry(k.as_str()).or_default() += 1;
    }
    let mut picked: Vec<(i64, &str, &Value)> = Vec::new();
    for t in &req.targets {
        if t.skip {
            continue;
        }
        if check_unique {
            match &t.key {
                Some(k) if multiplicity.get(k.as_str()) == Some(&1) => {}
                _ => continue,
            }
        }
        let (name, provenance) = match &t.names {
            Some(names) => {
                if names.len() != 1 {
                    continue;
                }
                (names[0].as_str(), &t.provenance)
            }
            None => {
                let Some(offered) = t.key.as_deref().and_then(|k| choices.get(k)) else {
                    continue;
                };
                if offered.len() != 1 {
                    continue;
                }
                offered[0]
            }
        };
        if taken.contains(name) || claimed.contains(&t.id) {
            continue;
        }
        picked.push((t.id, name, provenance));
    }
    // A name offered to several targets has no single owner: give it to none of them.
    let mut counts: HashMap<&str, usize> = HashMap::new();
    for (_, n, _) in &picked {
        *counts.entry(n).or_default() += 1;
    }
    picked
        .into_iter()
        .filter(|(_, n, _)| counts[n] == 1)
        .take(req.limit)
        .map(|(id, n, p)| Candidate { id, name: n.to_string(), provenance: p.clone() })
        .collect()
}

pub fn serve() -> i32 {
    let mut input = String::new();
    if io::stdin().read_to_string(&mut input).is_err() {
        return 1;
    }
    let req: Request = match serde_json::from_str(&input) {
        Ok(r) => r,
        Err(_) => return 1,
    };
    match serde_json::to_string(&Response { candidates: select(req) }) {
        Ok(out) => {
            println!("{out}");
            0
        }
        Err(_) => 1,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn run(v: Value) -> Vec<(i64, String)> {
        select(serde_json::from_value(v).unwrap()).into_iter().map(|c| (c.id, c.name)).collect()
    }

    #[test]
    fn ambiguous_names_and_shared_names_are_dropped() {
        let out = run(json!({
            "donors": [{"key": "a", "name": "alpha"}, {"key": "b", "name": "beta"}, {"key": "b", "name": "beta2"},
                       {"key": "c", "name": "gamma"}, {"key": "d", "name": "gamma"}],
            "targets": [{"id": 1, "key": "a"}, {"id": 2, "key": "b"}, {"id": 3, "key": "c"}, {"id": 4, "key": "d"},
                        {"id": 5, "key": "a", "skip": true}],
            "limit": 32
        }));
        assert_eq!(out, vec![(1, "alpha".to_string())]);
    }

    #[test]
    fn taken_claimed_unique_keys_and_limit() {
        let out = run(json!({
            "targets": [{"id": 1, "key": "k1", "names": ["one"]}, {"id": 2, "key": "k2", "names": ["two"]},
                        {"id": 3, "key": "k3", "names": ["three"]}, {"id": 4, "key": "k4", "names": ["four"]},
                        {"id": 5, "key": "k5", "names": ["five"]}],
            "taken": ["two"], "claimed": [3], "unique_keys": ["k1", "k2", "k3", "k4", "k4", "k5"], "limit": 1
        }));
        assert_eq!(out, vec![(1, "one".to_string())]);
    }
}
