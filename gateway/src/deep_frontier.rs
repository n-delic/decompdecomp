//! Deep Permuter frontier/beam scheduling and SQLite bookkeeping (`deep-frontier` subcommand).
//!
//! Mirrors `Frontier.offer` beam selection/deduplication from `decompnet.app.search_frontier`
//! and `deep_permutation_passes` SQLite bookkeeping from `decompnet.app.deep_permuter` so
//! frontier ranking and pass-state queries run in Rust without holding the Python GIL.

use rusqlite::{Connection, OpenFlags};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{HashMap, HashSet};
use std::io::{self, Read};
use std::time::Duration;

const DEFAULT_WIDTH: usize = 6;
const DEFAULT_REGIONAL_SLOTS: usize = 2;

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
enum Request {
    SelectFrontier(SelectFrontierRequest),
    StalledPasses(StalledPassesRequest),
    RecordPass(RecordPassRequest),
}

#[derive(Deserialize)]
struct SelectFrontierRequest {
    #[serde(default = "default_width")]
    width: usize,
    #[serde(default = "default_regional_slots")]
    regional_slots: usize,
    baseline_score: Option<i64>,
    baseline_axes: Option<[i64; 2]>,
    #[serde(default)]
    baseline_missing_operations: i64,
    nodes: Vec<FrontierNode>,
}

fn default_width() -> usize {
    DEFAULT_WIDTH
}

fn default_regional_slots() -> usize {
    DEFAULT_REGIONAL_SLOTS
}

#[derive(Deserialize)]
struct FrontierNode {
    score: i64,
    fitness: i64,
    frame_distance: i64,
    damage: i64,
    #[serde(default)]
    layout: Vec<i64>,
    axes: Option<[i64; 2]>,
    frame_gap: Option<i64>,
    #[serde(default)]
    mask_recovery: bool,
    #[serde(default)]
    pipeline_recovery: bool,
    #[serde(default)]
    allocation_bridge: bool,
    position_differences: Option<i64>,
    #[serde(default)]
    missing_operations: i64,
    #[serde(default)]
    repaired_len: usize,
    #[serde(default)]
    structure_recovery: bool,
    #[serde(default)]
    region_gain: i64,
    region_shape: Option<Value>,
    #[serde(default)]
    kind: Value,
    #[serde(default)]
    allocation: Value,
    #[serde(default)]
    output: String,
}

#[derive(Serialize)]
struct SelectFrontierResponse {
    selected_indices: Vec<usize>,
}

#[derive(Deserialize)]
struct StalledPassesRequest {
    db_path: String,
    function_id: i64,
}

#[derive(Serialize)]
struct StalledPassesResponse {
    stalled_passes: i64,
}

#[derive(Deserialize)]
struct RecordPassRequest {
    db_path: String,
    function_id: i64,
    state: String,
    #[serde(default)]
    result: Value,
    #[serde(default)]
    error: String,
    completed_at: Option<f64>,
}

#[derive(Serialize)]
struct RecordPassResponse {
    ok: bool,
}

/// Matches Python's `min(iterable, key=...)` tie-breaking: the first minimum wins.
fn first_min_by_key<T, K: Ord>(
    iter: impl Iterator<Item = T>,
    mut key: impl FnMut(&T) -> K,
) -> Option<T> {
    let mut best: Option<(K, T)> = None;
    for item in iter {
        let k = key(&item);
        if best.as_ref().is_none_or(|(bk, _)| k < *bk) {
            best = Some((k, item));
        }
    }
    best.map(|(_, item)| item)
}

fn push_unique(selected: &mut Vec<usize>, idx: usize) {
    if !selected.contains(&idx) {
        selected.push(idx);
    }
}

fn select_frontier(req: &SelectFrontierRequest) -> Vec<usize> {
    let n = req.nodes.len();
    if n == 0 || req.width == 0 {
        return Vec::new();
    }

    let mut numeric: Vec<usize> = (0..n).collect();
    numeric.sort_by_key(|&i| {
        let node = &req.nodes[i];
        (node.score, node.fitness, node.frame_distance)
    });

    let mut structural: Vec<usize> = (0..n).collect();
    structural.sort_by_key(|&i| {
        let node = &req.nodes[i];
        (node.damage, node.fitness, node.frame_distance, node.score)
    });

    let mut selected: Vec<usize> = vec![numeric[0]];

    // Preserve one measured alternate tail/storage topology independently of numeric score.
    if let Some(base_score) = req.baseline_score {
        let first_layout = &req.nodes[selected[0]].layout;
        if let Some(idx) = first_min_by_key(
            (0..n).filter(|&i| {
                &req.nodes[i].layout != first_layout && req.nodes[i].score <= base_score * 4
            }),
            |&i| (req.nodes[i].fitness, req.nodes[i].score),
        ) {
            selected.push(idx);
        }
    }

    // Allocation and ordering are separate search lanes.
    if let (Some(base_axes), Some(base_score)) = (req.baseline_axes, req.baseline_score) {
        for axis in [0usize, 1usize] {
            if let Some(idx) = first_min_by_key(
                (0..n).filter(|&i| {
                    req.nodes[i]
                        .axes
                        .is_some_and(|a| a[axis] < base_axes[axis])
                        && req.nodes[i].score <= base_score * 4
                }),
                |&i| (req.nodes[i].axes.unwrap()[axis], req.nodes[i].score),
            ) {
                push_unique(&mut selected, idx);
            }
        }
    }

    // One body-correct root survives even a large score regression.
    if let Some(idx) = first_min_by_key(
        (0..n).filter(|&i| req.nodes[i].frame_gap.is_some_and(|g| g != 0)),
        |&i| (req.nodes[i].frame_gap.unwrap(), req.nodes[i].score),
    ) {
        push_unique(&mut selected, idx);
    }

    // Mask recovery.
    if let Some(base_score) = req.baseline_score {
        if let Some(idx) = first_min_by_key(
            (0..n).filter(|&i| req.nodes[i].score <= base_score * 4 && req.nodes[i].mask_recovery),
            |&i| {
                (
                    req.nodes[i].missing_operations,
                    req.nodes[i].fitness,
                    req.nodes[i].score,
                )
            },
        ) {
            push_unique(&mut selected, idx);
        }
    }

    // Pipeline recovery.
    if let Some(base_score) = req.baseline_score {
        if let Some(idx) = first_min_by_key(
            (0..n)
                .filter(|&i| req.nodes[i].score <= base_score * 4 && req.nodes[i].pipeline_recovery),
            |&i| (req.nodes[i].fitness, req.nodes[i].score),
        ) {
            push_unique(&mut selected, idx);
        }
    }

    // Allocation bridge.
    if let Some(base_score) = req.baseline_score {
        if let Some(idx) = first_min_by_key(
            (0..n).filter(|&i| {
                req.nodes[i].score <= base_score * 2 && req.nodes[i].allocation_bridge
            }),
            |&i| req.nodes[i].score,
        ) {
            push_unique(&mut selected, idx);
        }
    }

    // Position differences.
    if let Some(idx) = first_min_by_key(
        (0..n).filter(|&i| req.nodes[i].position_differences.is_some()),
        |&i| (req.nodes[i].position_differences.unwrap(), req.nodes[i].score),
    ) {
        push_unique(&mut selected, idx);
    }

    // Root-operation recovery.
    if let Some(base_score) = req.baseline_score {
        if let Some(idx) = first_min_by_key(
            (0..n).filter(|&i| {
                req.nodes[i].score <= base_score * 2
                    && req.nodes[i].missing_operations < req.baseline_missing_operations
            }),
            |&i| {
                (
                    req.nodes[i].missing_operations,
                    req.nodes[i].fitness,
                    req.nodes[i].score,
                )
            },
        ) {
            push_unique(&mut selected, idx);
        }
    }

    // Repaired target locations.
    let mut repaired_nodes: Vec<usize> = (0..n).filter(|&i| req.nodes[i].repaired_len > 0).collect();
    repaired_nodes.sort_by_key(|&i| {
        let node = &req.nodes[i];
        (
            -(node.repaired_len as i64),
            node.damage,
            node.fitness,
            node.score,
        )
    });
    if let Some(&first_repaired) = repaired_nodes.first() {
        push_unique(&mut selected, first_repaired);
    }

    // Structure recovery (first in structural order).
    if let Some(base_score) = req.baseline_score {
        if let Some(&idx) = structural.iter().find(|&&i| {
            req.nodes[i].score <= base_score * 2 && req.nodes[i].structure_recovery
        }) {
            push_unique(&mut selected, idx);
        }
    }

    // Regional choices.
    if req.regional_slots > 0 {
        let mut regional_order: Vec<usize> = (0..n).collect();
        regional_order.sort_by_key(|&i| {
            let node = &req.nodes[i];
            (-node.region_gain, node.damage, node.score)
        });
        let mut shapes: HashSet<String> = HashSet::new();
        let mut reg_count = 0usize;
        for idx in regional_order {
            let node = &req.nodes[idx];
            if node.region_gain <= 0 {
                continue;
            }
            let Some(shape) = &node.region_shape else {
                continue;
            };
            let key = shape.to_string();
            if shapes.insert(key) {
                push_unique(&mut selected, idx);
                reg_count += 1;
                if reg_count == req.regional_slots {
                    break;
                }
            }
        }
    }

    // Distinct failure kinds from structural order.
    for &idx in &structural {
        let kind = &req.nodes[idx].kind;
        if !selected.iter().any(|&s| &req.nodes[s].kind == kind) {
            selected.push(idx);
        }
    }

    // Distinct allocation signatures from structural order.
    for &idx in &structural {
        let alloc = &req.nodes[idx].allocation;
        if !selected.iter().any(|&s| &req.nodes[s].allocation == alloc) {
            selected.push(idx);
        }
    }

    // Remaining structural candidates.
    for &idx in &structural {
        push_unique(&mut selected, idx);
    }

    // Bound output duplicates (max 2 per output digest) and cap at width.
    let mut final_selected: Vec<usize> = Vec::with_capacity(req.width.min(selected.len()));
    let mut counts: HashMap<&str, usize> = HashMap::new();
    for idx in selected {
        let key = req.nodes[idx].output.as_str();
        let count = counts.entry(key).or_insert(0);
        if *count >= 2 {
            continue;
        }
        *count += 1;
        final_selected.push(idx);
        if final_selected.len() == req.width {
            break;
        }
    }

    final_selected
}

fn query_stalled_passes(req: &StalledPassesRequest) -> i64 {
    let flags = OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX;
    let Ok(conn) = Connection::open_with_flags(&req.db_path, flags) else {
        return 0;
    };
    let _ = conn.busy_timeout(Duration::from_millis(5000));
    let raw: Result<Option<String>, _> = conn.query_row(
        "SELECT result FROM deep_permutation_passes WHERE function_id = ?1",
        [req.function_id],
        |row| row.get(0),
    );
    let Ok(Some(text)) = raw else {
        return 0;
    };
    let Ok(parsed) = serde_json::from_str::<Value>(&text) else {
        return 0;
    };
    parsed
        .get("stalled_passes")
        .and_then(|v| {
            v.as_i64()
                .or_else(|| v.as_f64().map(|f| f as i64))
                .or_else(|| v.as_str().and_then(|s| s.parse::<i64>().ok()))
        })
        .unwrap_or(0)
        .max(0)
}

/// Passes in a row that finished a function with no improvement (what `deep_permuter.stalled_passes` asks), for `deep-permute`.
pub fn stalled_passes(db_path: &str, function_id: i64) -> i64 {
    query_stalled_passes(&StalledPassesRequest { db_path: db_path.to_string(), function_id })
}

fn record_pass(req: &RecordPassRequest) -> Result<(), String> {
    let conn = Connection::open(&req.db_path).map_err(|e| format!("open db: {e}"))?;
    let _ = conn.busy_timeout(Duration::from_millis(5000));
    let result_json = serde_json::to_string(&req.result).map_err(|e| format!("serialize result: {e}"))?;
    conn.execute(
        "INSERT OR REPLACE INTO deep_permutation_passes(function_id, state, result, error, completed_at) VALUES(?1, ?2, ?3, ?4, ?5)",
        rusqlite::params![req.function_id, req.state, result_json, req.error, req.completed_at],
    )
    .map_err(|e| format!("write pass: {e}"))?;
    Ok(())
}

/// One `select_frontier` request (the JSON `deep-frontier` reads), answered in this process: the selected indices, or why not.
/// `deep-lanes` serves these over its pipe, so the Python search no longer starts a process for every pick.
pub fn select_frontier_value(request: &serde_json::Value) -> Result<Vec<usize>, String> {
    let req: SelectFrontierRequest = serde_json::from_value(request.clone()).map_err(|err| format!("parse request: {err}"))?;
    Ok(select_frontier(&req))
}

pub fn serve() -> i32 {
    let mut input = String::new();
    if let Err(err) = io::stdin().read_to_string(&mut input) {
        eprintln!("deep-frontier: read stdin: {err}");
        return 1;
    }
    let req: Request = match serde_json::from_str(&input) {
        Ok(r) => r,
        Err(err) => {
            eprintln!("deep-frontier: parse request: {err}");
            return 1;
        }
    };
    let out = match req {
        Request::SelectFrontier(r) => {
            serde_json::to_string(&SelectFrontierResponse {
                selected_indices: select_frontier(&r),
            })
        }
        Request::StalledPasses(r) => {
            serde_json::to_string(&StalledPassesResponse {
                stalled_passes: query_stalled_passes(&r),
            })
        }
        Request::RecordPass(r) => match record_pass(&r) {
            Ok(()) => serde_json::to_string(&RecordPassResponse { ok: true }),
            Err(err) => {
                eprintln!("deep-frontier: {err}");
                return 1;
            }
        },
    };
    match out {
        Ok(text) => {
            println!("{text}");
            0
        }
        Err(err) => {
            eprintln!("deep-frontier: serialize response: {err}");
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn node(score: i64, output: &str) -> FrontierNode {
        FrontierNode {
            score,
            fitness: score,
            frame_distance: 0,
            damage: 0,
            layout: vec![0, 0, 0, 0, 0, 0, 0],
            axes: None,
            frame_gap: None,
            mask_recovery: false,
            pipeline_recovery: false,
            allocation_bridge: false,
            position_differences: None,
            missing_operations: 0,
            repaired_len: 0,
            structure_recovery: false,
            region_gain: 0,
            region_shape: None,
            kind: json!("register"),
            allocation: json!("sig0"),
            output: output.to_string(),
        }
    }

    #[test]
    fn selects_numeric_best_and_caps_width_and_duplicate_outputs() {
        let mut nodes = vec![node(10, "out_a"), node(20, "out_a"), node(30, "out_a")];
        for i in 0..10 {
            nodes.push(node(40 + i, &format!("out_{i}")));
        }
        let req = SelectFrontierRequest {
            width: 6,
            regional_slots: 2,
            baseline_score: Some(100),
            baseline_axes: None,
            baseline_missing_operations: 0,
            nodes,
        };
        let selected = select_frontier(&req);
        assert_eq!(selected.len(), 6);
        assert_eq!(selected[0], 0);
        // Third copy of "out_a" (index 2) is dropped by the max-2 output dedup cap.
        assert!(selected.contains(&1));
        assert!(!selected.contains(&2));
    }

    #[test]
    fn preserves_axes_and_regional_slots() {
        let mut base = node(10, "o0");
        base.axes = Some([0, 1]);
        let mut ordered = node(30, "o1");
        ordered.axes = Some([1, 0]);
        let mut reg = node(50, "o2");
        reg.region_gain = 3;
        reg.region_shape = Some(json!([["r0", 1]]));
        let mut nodes = vec![base, ordered, reg];
        for i in 0..8 {
            nodes.push(node(11 + i, &format!("fill_{i}")));
        }
        let req = SelectFrontierRequest {
            width: 6,
            regional_slots: 2,
            baseline_score: Some(10),
            baseline_axes: Some([0, 1]),
            baseline_missing_operations: 0,
            nodes,
        };
        let selected = select_frontier(&req);
        assert_eq!(selected.len(), 6);
        assert!(selected.contains(&0));
        assert!(selected.contains(&1));
        assert!(selected.contains(&2));
    }

    #[test]
    fn sqlite_bookkeeping_roundtrip() {
        let dir = std::env::temp_dir().join(format!("deep_frontier_test_{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let db_path = dir.join("test.sqlite3");
        let db_str = db_path.to_string_lossy().to_string();
        let conn = Connection::open(&db_str).unwrap();
        conn.execute(
            "CREATE TABLE deep_permutation_passes(
                function_id INTEGER PRIMARY KEY,
                state TEXT,
                result TEXT,
                error TEXT,
                completed_at REAL
            )",
            [],
        )
        .unwrap();
        drop(conn);

        assert_eq!(
            query_stalled_passes(&StalledPassesRequest {
                db_path: db_str.clone(),
                function_id: 42,
            }),
            0
        );

        record_pass(&RecordPassRequest {
            db_path: db_str.clone(),
            function_id: 42,
            state: "completed".into(),
            result: json!({"stalled_passes": 3}),
            error: String::new(),
            completed_at: Some(1234.5),
        })
        .unwrap();

        assert_eq!(
            query_stalled_passes(&StalledPassesRequest {
                db_path: db_str.clone(),
                function_id: 42,
            }),
            3
        );
        let _ = std::fs::remove_dir_all(&dir);
    }
}
