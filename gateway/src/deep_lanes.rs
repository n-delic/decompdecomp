//! `decomp-mcp-gateway deep-lanes`: one long-lived process that runs many Deep Permuter searches (`deep-permute` turns) at once,
//! each on its own thread, and answers the Python search's frontier picks in-process.
//!
//! Before this, every function a pass searched in Rust started its own `deep-permute` process, and every frontier pick of the
//! Python search started a `deep-frontier` process: in a pass on an N64 game the lanes spent about 520 CPU seconds starting
//! `deep-frontier` alone (forking from a large Python process is costly). The app (app/rust_permuter.py, `LaneServer`) starts
//! this once per process and sends it turns over a pipe.
//!
//! Protocol, one JSON object per line.
//!   stdin   {"cmd":"turn","ident":N,"args":[the deep-permute arguments][,"host_judge":true]}   start a search on its own thread
//!           {"cmd":"stop","ident":N}                                       stop that search (it saves what it verified, says done)
//!           {"cmd":"judge_reply","ident":N,"req_id":R,"reply":{..}}        the host's answer to a turn's `judge` or `records` request
//!           {"cmd":"frontier","ident":N,"request":{select_frontier JSON}}  pick the beam (deep_frontier.rs), answered at once
//!           {"cmd":"weights","ident":N,"db":..,"profile":..,"focus":..}   the adaptive repair weights (adaptive.rs), answered at once
//!           {"cmd":"adaptive_record","db":..,"profile":..,"focus":..,"family":..,"counts":[5]}   a trial's outcome, no answer
//!           {"cmd":"generate","ident":N,"request":{"calls":[..]}}         proposal calls on decomp-repair's Rust (deep_generate.rs),
//!                                                                          answered on their own thread
//!           {"cmd":"shutdown"}  (or end of input)                          stop every search, wait for them, exit
//!   stdout  every line a turn's search writes (deep-permute's protocol), with "ident" added
//!           {"type":"judge","ident":N,"req_id":R,"source":".."[,"family":".."]}    ask the host to judge one candidate (answered by `judge_reply`)
//!           {"type":"records","ident":N,"req_id":R,"items":[..],"bases":{..}}      ask the host to write a batch of records (answered by `judge_reply`)
//!           {"type":"parity","ident":N,"source":"..","native":S,"app":A|null}      advisory parity note (no reply)
//!           {"type":"improved","ident":N,"function_id":F,"score":S,"family":".."} non-blocking notice of a native improvement commit
//!           {"type":"ended","ident":N,"code":C}                           the turn's thread finished (always after its `done`)
//!           {"type":"frontier","ident":N,"selected_indices":[..]} or {"type":"frontier","ident":N,"error":"..."}
//!           {"type":"weights","ident":N,"factors":{family: factor}} or {"type":"weights","ident":N,"error":"..."}
//!           {"type":"generate","ident":N,"results":[{"value":[..]} | {"unsupported":".."}],"ms":T} or {"type":"generate","ident":N,"unsupported":".."}
//! A turn is exactly `deep-permute` with those arguments (same engine, judges, records and saves): only the process is shared.
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::io::{BufRead, Write};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use crate::deep_permute::{Judge, Out, Verdict};

const USAGE: &str = "usage: decomp-mcp-gateway deep-lanes   (stdin: {\"cmd\":\"turn\",\"ident\":N,\"args\":[deep-permute arguments]} | \
{\"cmd\":\"stop\",\"ident\":N} | {\"cmd\":\"judge_reply\",\"ident\":N,\"req_id\":R,\"reply\":{..}} | {\"cmd\":\"frontier\",\"ident\":N,\"request\":{..}} | {\"cmd\":\"weights\",..} | {\"cmd\":\"generate\",\"ident\":N,\"request\":{..}} | {\"cmd\":\"adaptive_record\",..} | {\"cmd\":\"judge_score\",\"ident\":N,\"plan\":P,\"source\":S[,\"detail\":true]} | {\"cmd\":\"judge_batch\",\"ident\":N,\"workers\":W,\"jobs\":[..]} | {\"cmd\":\"judge_evict\",\"plans\":[..]} | {\"cmd\":\"rss\",\"ident\":N} | {\"cmd\":\"shutdown\"}; stdout: deep-permute's events with \"ident\", \
{\"type\":\"judge\"}, {\"type\":\"records\"}, {\"type\":\"parity\"}, {\"type\":\"ended\"}, {\"type\":\"frontier\"}, {\"type\":\"judge_score\"}, {\"type\":\"judge_batch\"}, {\"type\":\"rss\"})";
/// How long a shutdown waits for searches to save and say `done` before the process exits anyway.
const SHUTDOWN_GRACE: Duration = Duration::from_secs(10);

/// Current resident set size (RSS) of this process in bytes, or `None` on unsupported platforms.
#[cfg(target_os = "macos")]
pub fn current_rss_bytes() -> Option<u64> {
    #[repr(C)]
    struct MachTaskBasicInfo {
        virtual_size: u64,
        resident_size: u64,
        resident_size_max: u64,
        user_time_sec: i32,
        user_time_usec: i32,
        system_time_sec: i32,
        system_time_usec: i32,
        policy: i32,
        suspend_count: i32,
    }
    const MACH_TASK_BASIC_INFO: i32 = 20;
    const MACH_TASK_BASIC_INFO_COUNT: u32 = (std::mem::size_of::<MachTaskBasicInfo>() / std::mem::size_of::<u32>()) as u32;
    extern "C" {
        static mach_task_self_: u32;
        fn task_info(target_task: u32, flavor: i32, task_info_out: *mut u32, task_info_out_cnt: *mut u32) -> i32;
    }
    let mut info = std::mem::MaybeUninit::<MachTaskBasicInfo>::zeroed();
    let mut count = MACH_TASK_BASIC_INFO_COUNT;
    // SAFETY: `info` has size `MACH_TASK_BASIC_INFO_COUNT` u32 words and matches `<mach/task_info.h>`.
    let kr = unsafe { task_info(mach_task_self_, MACH_TASK_BASIC_INFO, info.as_mut_ptr().cast::<u32>(), &mut count) };
    if kr == 0 {
        let info = unsafe { info.assume_init() };
        Some(info.resident_size)
    } else {
        None
    }
}

/// Current resident set size (RSS) of this process in bytes, or `None` on unsupported platforms.
#[cfg(target_os = "linux")]
pub fn current_rss_bytes() -> Option<u64> {
    extern "C" {
        fn getpagesize() -> std::ffi::c_int;
    }
    let statm = std::fs::read_to_string("/proc/self/statm").ok()?;
    let resident_pages: u64 = statm.split_whitespace().nth(1)?.parse().ok()?;
    let page_size = unsafe { getpagesize() };
    if page_size <= 0 {
        return None;
    }
    resident_pages.checked_mul(page_size as u64)
}

#[cfg(not(any(target_os = "macos", target_os = "linux")))]
pub fn current_rss_bytes() -> Option<u64> {
    None
}

/// A turn's output: whole lines, each tagged with the turn's ident, written to the shared stream under its lock.
struct Tagged {
    ident: u64,
    shared: Out,
    pending: Vec<u8>,
}

impl Write for Tagged {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        self.pending.extend_from_slice(bytes);
        while let Some(end) = self.pending.iter().position(|&b| b == b'\n') {
            let line: Vec<u8> = self.pending.drain(..=end).collect();
            let text = String::from_utf8_lossy(&line);
            let text = text.trim();
            if text.is_empty() {
                continue;
            }
            let tagged = match serde_json::from_str::<Value>(text) {
                Ok(Value::Object(mut map)) => {
                    map.insert("ident".into(), json!(self.ident));
                    Value::Object(map)
                }
                _ => json!({"type": "line", "ident": self.ident, "text": text}),
            };
            write_line(&self.shared, &tagged);
        }
        Ok(bytes.len())
    }

    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

fn write_line(out: &Out, value: &Value) {
    let mut out = out.lock().unwrap();
    let _ = writeln!(out, "{value}");
    let _ = out.flush();
}

/// The running turns: their stop flags and threads.
#[derive(Default)]
struct Turns {
    stops: HashMap<u64, Arc<AtomicBool>>,
    threads: Vec<thread::JoinHandle<()>>,
}

/// Pending host-judge replies across all turns, keyed by `(turn ident, req_id)`.
#[derive(Default)]
struct HostReplies {
    closed: bool,
    stopped_turns: HashSet<u64>,
    pending: HashMap<(u64, u64), mpsc::Sender<Value>>,
}

impl HostReplies {
    fn register(&mut self, ident: u64, req_id: u64) -> Option<mpsc::Receiver<Value>> {
        if self.closed || self.stopped_turns.contains(&ident) {
            return None;
        }
        let (tx, rx) = mpsc::channel();
        self.pending.insert((ident, req_id), tx);
        Some(rx)
    }

    fn deliver(&mut self, ident: u64, req_id: u64, reply: Value) {
        if let Some(tx) = self.pending.remove(&(ident, req_id)) {
            let _ = tx.send(reply);
        }
    }

    fn stop_turn(&mut self, ident: u64) {
        self.stopped_turns.insert(ident);
        self.pending.retain(|(id, _), _| *id != ident);
    }

    fn finish_turn(&mut self, ident: u64) {
        self.stopped_turns.remove(&ident);
        self.pending.retain(|(id, _), _| *id != ident);
    }

    fn close_all(&mut self) {
        self.closed = true;
        self.pending.clear();
    }
}

/// A `Judge` that routes authoritative/declined judge, records and parity calls back over the `deep-lanes` stdio pipe
/// to the Python host (which already has `RomNetwork` loaded in memory), avoiding per-function `deep_judge_worker`
/// Python processes.
struct HostJudge {
    ident: u64,
    out: Out,
    replies: Arc<Mutex<HostReplies>>,
    next_req: AtomicU64,
}

impl HostJudge {
    fn new(ident: u64, out: Out, replies: Arc<Mutex<HostReplies>>) -> HostJudge {
        HostJudge { ident, out, replies, next_req: AtomicU64::new(0) }
    }

    fn ask(&self, source: &str, family: Option<&str>) -> Verdict {
        let req_id = self.next_req.fetch_add(1, Ordering::Relaxed) + 1;
        let rx = {
            let mut guard = self.replies.lock().unwrap();
            guard.register(self.ident, req_id)
        };
        let Some(rx) = rx else {
            return Verdict { score: None, matched: false, fatal: Some("the judge was stopped".into()) };
        };
        let mut msg = json!({"type": "judge", "ident": self.ident, "req_id": req_id, "source": source});
        if let Some(family) = family.filter(|f| !f.is_empty()) {
            msg["family"] = json!(family);
        }
        write_line(&self.out, &msg);
        match rx.recv() {
            Ok(reply) => Verdict {
                score: reply["score"].as_i64(),
                matched: reply["matched"].as_bool().unwrap_or(false),
                fatal: reply["fatal"].as_str().map(str::to_string),
            },
            Err(_) => Verdict { score: None, matched: false, fatal: Some("the judge process ended".into()) },
        }
    }
}

impl Judge for HostJudge {
    fn judge(&self, source: &str) -> Verdict {
        self.ask(source, None)
    }

    fn judge_family(&self, source: &str, family: &str) -> Verdict {
        self.ask(source, Some(family))
    }

    fn parity(&self, source: &str, native: i64, app: Option<i64>) {
        let stopped = {
            let guard = self.replies.lock().unwrap();
            guard.closed || guard.stopped_turns.contains(&self.ident)
        };
        if !stopped {
            write_line(&self.out, &json!({"type": "parity", "ident": self.ident, "source": source, "native": native, "app": app}));
        }
    }

    fn records(&self, items: &[Value], bases: &serde_json::Map<String, Value>) -> usize {
        if items.is_empty() {
            return 0;
        }
        let req_id = self.next_req.fetch_add(1, Ordering::Relaxed) + 1;
        let rx = {
            let mut guard = self.replies.lock().unwrap();
            guard.register(self.ident, req_id)
        };
        let Some(rx) = rx else { return 0 };
        write_line(&self.out, &json!({"type": "records", "ident": self.ident, "req_id": req_id, "items": items, "bases": bases}));
        match rx.recv() {
            Ok(reply) => {
                if let Some(error) = reply["error"].as_str() {
                    eprintln!("deep judge: the records were not written: {error}");
                }
                reply["written"].as_u64().unwrap_or(0) as usize
            }
            Err(_) => 0,
        }
    }

    fn stop(&self, _grace: Duration) {
        self.replies.lock().unwrap().stop_turn(self.ident);
    }
}

/// What the process's default engine library is (`deep-permute`'s serve reads it the same way).
fn with_engine_default(mut args: Vec<String>) -> Vec<String> {
    if !args.iter().any(|a| a == "--engine-lib") {
        if let Some(path) = std::env::var("DECOMP_REPAIR_ENGINE_LIB").ok().filter(|text| !text.is_empty()) {
            args.extend(["--engine-lib".to_string(), path]);
        }
    }
    args
}

fn start_turn(turns: &Arc<Mutex<Turns>>, replies: &Arc<Mutex<HostReplies>>, out: &Out, ident: u64, args: Vec<String>, host_judge: bool) {
    let stop = Arc::new(AtomicBool::new(false));
    let tagged: Out = Arc::new(Mutex::new(Box::new(Tagged { ident, shared: Arc::clone(out), pending: Vec::new() })));
    let shared = Arc::clone(out);
    let registry = Arc::clone(turns);
    let replies_for_thread = Arc::clone(replies);
    let flag = Arc::clone(&stop);
    let judge: Option<Arc<dyn Judge>> = if host_judge {
        Some(Arc::new(HostJudge::new(ident, Arc::clone(out), Arc::clone(replies))))
    } else {
        None
    };
    let handle = thread::Builder::new().name(format!("deep-lane-{ident}")).spawn(move || {
        let code = crate::deep_permute::run_with_judge(&with_engine_default(args), &tagged, &flag, judge);
        let _ = tagged.lock().unwrap().flush();
        replies_for_thread.lock().unwrap().finish_turn(ident);
        {
            let mut guard = registry.lock().unwrap();
            guard.stops.remove(&ident);
            guard.threads.retain(|thread| !thread.is_finished());
        }
        write_line(&shared, &json!({"type": "ended", "ident": ident, "code": code, "rss_bytes": current_rss_bytes()}));
    });
    let mut guard = turns.lock().unwrap();
    match handle {
        Ok(handle) => {
            guard.stops.insert(ident, stop);
            guard.threads.retain(|thread| !thread.is_finished());
            guard.threads.push(handle);
        }
        Err(error) => {
            drop(guard);
            write_line(out, &json!({"type": "done", "ident": ident, "reason": "error", "tried": 0, "compiled": 0, "best": Value::Null,
                                    "message": format!("the lane could not start a thread: {error}")}));
            write_line(out, &json!({"type": "ended", "ident": ident, "code": 1}));
        }
    }
}

fn frontier(out: &Out, ident: u64, request: &Value) {
    let reply = match crate::deep_frontier::select_frontier_value(request) {
        Ok(indices) => json!({"type": "frontier", "ident": ident, "selected_indices": indices}),
        Err(error) => json!({"type": "frontier", "ident": ident, "error": error}),
    };
    write_line(out, &reply);
}

/// A `generate` request, answered on its own thread so a long one holds up neither the turns nor the other commands.
fn generate(out: &Out, ident: u64, request: Value) {
    let shared = Arc::clone(out);
    let answer = move || {
        let mut reply = crate::deep_generate::answer(&request);
        reply["type"] = json!("generate");
        reply["ident"] = json!(ident);
        write_line(&shared, &reply);
    };
    if let Err(error) = thread::Builder::new().name(format!("deep-generate-{ident}")).spawn(answer) {
        write_line(out, &json!({"type": "generate", "ident": ident, "unsupported": format!("no thread for the request: {error}")}));
    }
}

/// Bounded cache of loaded native judge plans shared by `judge_score` and `judge_batch` requests inside `deep-lanes`,
/// avoiding per-turn `deep-judge-score` and per-prefetch `deep-judge-batch` subprocess launches.
const MAX_JUDGE_PLANS: usize = 64;

#[derive(Default)]
struct JudgePlans {
    plans: Mutex<HashMap<String, Arc<crate::deep_judge::Shared>>>,
}

impl JudgePlans {
    fn get_or_load(&self, path: &str) -> Result<Arc<crate::deep_judge::Shared>, String> {
        if let Some(shared) = self.plans.lock().unwrap().get(path).cloned() {
            return Ok(shared);
        }
        let loaded = crate::deep_judge::load_shared(path)?;
        let mut map = self.plans.lock().unwrap();
        if map.len() >= MAX_JUDGE_PLANS {
            map.clear();
        }
        Ok(Arc::clone(map.entry(path.to_string()).or_insert(loaded)))
    }

    fn evict(&self, paths: &[String]) {
        let mut map = self.plans.lock().unwrap();
        for path in paths {
            map.remove(path);
        }
    }
}

/// Answer one pre-search profile `judge_score` request on its own thread (equivalent to `deep-judge-score --plan-per-line`).
fn judge_score(plans: &Arc<JudgePlans>, out: &Out, ident: u64, plan: String, source: String, detail: bool) {
    let plans = Arc::clone(plans);
    let shared = Arc::clone(out);
    let run = move || {
        let mut reply = match plans.get_or_load(&plan) {
            Ok(judge) => crate::deep_judge::verdict_json(&judge, &source, detail),
            Err(why) => json!({"result": "declined", "why": why}),
        };
        reply["type"] = json!("judge_score");
        reply["ident"] = json!(ident);
        write_line(&shared, &reply);
    };
    if let Err(error) = thread::Builder::new().name(format!("deep-judge-score-{ident}")).spawn(run) {
        write_line(out, &json!({"type": "judge_score", "ident": ident, "result": "declined", "why": format!("no thread for judge_score: {error}")}));
    }
}

/// Answer a pre-search `judge_batch` request on its own worker threads (equivalent to `deep-judge-batch --workers W`).
fn judge_batch(plans: &Arc<JudgePlans>, out: &Out, ident: u64, workers: usize, jobs: Vec<Value>) {
    let plans = Arc::clone(plans);
    let shared = Arc::clone(out);
    let run = move || {
        let results = if jobs.is_empty() {
            Vec::new()
        } else {
            let worker_count = workers.clamp(1, 16).min(jobs.len());
            let queue = Mutex::new(jobs.into_iter());
            let collected = Mutex::new(Vec::<Value>::new());
            thread::scope(|scope| {
                for _ in 0..worker_count {
                    let plans = &plans;
                    let queue = &queue;
                    let collected = &collected;
                    scope.spawn(move || loop {
                        let job = {
                            let mut guard = queue.lock().unwrap();
                            guard.next()
                        };
                        let Some(job) = job else { break };
                        let mut reply = match job["plan"].as_str().map(|path| plans.get_or_load(path)) {
                            Some(Ok(judge)) => crate::deep_judge::verdict_json(&judge, job["source"].as_str().unwrap_or(""), job["detail"].as_bool().unwrap_or(false)),
                            Some(Err(why)) => json!({"result": "declined", "why": why}),
                            None => json!({"result": "declined", "why": "the job names no plan"}),
                        };
                        reply["id"] = job["id"].clone();
                        collected.lock().unwrap().push(reply);
                    });
                }
            });
            collected.into_inner().unwrap()
        };
        write_line(&shared, &json!({"type": "judge_batch", "ident": ident, "results": results}));
    };
    if let Err(error) = thread::Builder::new().name(format!("deep-judge-batch-{ident}")).spawn(run) {
        write_line(out, &json!({"type": "judge_batch", "ident": ident, "error": format!("no thread for judge_batch: {error}")}));
    }
}

/// Read commands from `input` until shutdown or its end, then stop every turn and wait (up to the grace) for them.
pub fn serve_on(input: impl BufRead, out: &Out) -> i32 {
    let turns = Arc::new(Mutex::new(Turns::default()));
    let replies = Arc::new(Mutex::new(HostReplies::default()));
    let adaptive = crate::adaptive::Store::default();
    let judge_plans = Arc::new(JudgePlans::default());
    for line in input.lines() {
        let Ok(line) = line else { break };
        let Ok(command) = serde_json::from_str::<Value>(line.trim()) else { continue };
        let ident = command["ident"].as_u64().unwrap_or(0);
        match command["cmd"].as_str() {
            Some("turn") => {
                let args = command["args"].as_array().map(|items| items.iter().filter_map(|a| a.as_str().map(str::to_string)).collect()).unwrap_or_default();
                let host_judge = command["host_judge"].as_bool().unwrap_or(false);
                start_turn(&turns, &replies, out, ident, args, host_judge);
            }
            Some("stop") => {
                if let Some(stop) = turns.lock().unwrap().stops.get(&ident) {
                    stop.store(true, Ordering::Relaxed);
                }
            }
            Some("judge_reply") => {
                if let Some(req_id) = command["req_id"].as_u64() {
                    replies.lock().unwrap().deliver(ident, req_id, command["reply"].clone());
                }
            }
            Some("frontier") => frontier(out, ident, &command["request"]),
            Some("weights") => write_line(out, &adaptive.answer(&command)),
            Some("adaptive_record") => adaptive.record(&command),
            Some("generate") => generate(out, ident, command["request"].clone()),
            Some("judge_score") => {
                let plan = command["plan"].as_str().unwrap_or("").to_string();
                let source = command["source"].as_str().unwrap_or("").to_string();
                let detail = command["detail"].as_bool().unwrap_or(false);
                judge_score(&judge_plans, out, ident, plan, source, detail);
            }
            Some("judge_batch") => {
                let workers = command["workers"].as_u64().unwrap_or(4) as usize;
                let jobs = command["jobs"].as_array().cloned().unwrap_or_default();
                judge_batch(&judge_plans, out, ident, workers, jobs);
            }
            Some("judge_evict") => {
                let paths: Vec<String> = command["plans"]
                    .as_array()
                    .map(|items| items.iter().filter_map(|p| p.as_str().map(str::to_string)).collect())
                    .unwrap_or_default();
                judge_plans.evict(&paths);
            }
            Some("rss") => write_line(out, &json!({"type": "rss", "ident": ident, "rss_bytes": current_rss_bytes()})),
            Some("shutdown") => break,
            _ => {}
        }
    }
    replies.lock().unwrap().close_all();
    let threads = {
        let mut guard = turns.lock().unwrap();
        for stop in guard.stops.values() {
            stop.store(true, Ordering::Relaxed);
        }
        std::mem::take(&mut guard.threads)
    };
    // A hung turn must not keep the process: wait for the rest up to the grace, then exit with it still running.
    let deadline = Instant::now() + SHUTDOWN_GRACE;
    for handle in threads {
        while !handle.is_finished() && Instant::now() < deadline {
            thread::sleep(Duration::from_millis(20));
        }
        if handle.is_finished() {
            let _ = handle.join();
        }
    }
    0
}

/// Decoupled stdout writer: `serve_on` (the stdin reader) and worker threads push formatted lines into an
/// unbounded channel and never block on stdout pipe backpressure, eliminating AB-BA stdin/stdout pipe deadlocks
/// with the Python host (`LaneServer`).
struct QueuedWriter {
    tx: mpsc::Sender<Vec<u8>>,
}

impl Write for QueuedWriter {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        if !bytes.is_empty() {
            let _ = self.tx.send(bytes.to_vec());
        }
        Ok(bytes.len())
    }

    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

fn queued_out(mut sink: Box<dyn Write + Send>) -> (Out, thread::JoinHandle<()>) {
    let (tx, rx) = mpsc::channel::<Vec<u8>>();
    let handle = thread::Builder::new()
        .name("deep-lanes-stdout".into())
        .spawn(move || {
            for chunk in rx {
                if sink.write_all(&chunk).is_err() {
                    break;
                }
                if chunk.ends_with(b"\n") {
                    let _ = sink.flush();
                }
            }
            let _ = sink.flush();
        })
        .expect("spawn deep-lanes-stdout writer thread");
    (Arc::new(Mutex::new(Box::new(QueuedWriter { tx }))), handle)
}

pub fn serve(args: &[String]) -> i32 {
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!("{USAGE}");
        return 0;
    }
    let (out, writer) = queued_out(Box::new(std::io::stdout()));
    let code = serve_on(std::io::stdin().lock(), &out);
    drop(out);
    let flush_deadline = Instant::now() + Duration::from_secs(2);
    while !writer.is_finished() && Instant::now() < flush_deadline {
        thread::sleep(Duration::from_millis(10));
    }
    if writer.is_finished() {
        let _ = writer.join();
    }
    std::process::exit(code) // (a hung turn's thread ends with the process)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn capture() -> (Out, Arc<Mutex<Vec<u8>>>) {
        struct Sink(Arc<Mutex<Vec<u8>>>);
        impl Write for Sink {
            fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
                self.0.lock().unwrap().extend_from_slice(bytes);
                Ok(bytes.len())
            }
            fn flush(&mut self) -> std::io::Result<()> {
                Ok(())
            }
        }
        let bytes = Arc::new(Mutex::new(Vec::new()));
        (Arc::new(Mutex::new(Box::new(Sink(Arc::clone(&bytes))))), bytes)
    }

    fn lines(bytes: &Arc<Mutex<Vec<u8>>>) -> Vec<Value> {
        String::from_utf8_lossy(&bytes.lock().unwrap()).lines().filter_map(|line| serde_json::from_str(line).ok()).collect()
    }

    const BASE: &str = "int f(int a) {\n    int x;\n    x = a + 1;\n    g(x);\n    h(a);\n    return x;\n}";
    const TARGET: &str = "int f(int a) {\n    int x;\n    g(x);\n    x = a + 1;\n    h(a);\n    return x;\n}";

    /// A project database with one open function whose draft is `BASE`, and a target file the stand-in judge compares to.
    fn project(tag: &str) -> (String, String) {
        let folder = std::env::temp_dir().join(format!("deep-lanes-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        std::fs::create_dir_all(&folder).unwrap();
        let db = folder.join("project.sqlite3");
        let conn = rusqlite::Connection::open(&db).unwrap();
        conn.execute_batch("CREATE TABLE functions (id INTEGER PRIMARY KEY, name TEXT, status TEXT, best_score INTEGER, best_source TEXT);").unwrap();
        conn.execute("INSERT INTO functions VALUES (1, 'f', 'open', 9, ?1)", [BASE]).unwrap();
        let target = folder.join("target.c");
        std::fs::write(&target, TARGET).unwrap();
        (db.to_string_lossy().into_owned(), target.to_string_lossy().into_owned())
    }

    fn turn(ident: u64, db: &str, target: &str, minutes: &str, delay: &str) -> String {
        json!({"cmd": "turn", "ident": ident, "args": ["--project-db", db, "--function", "1", "--minutes", minutes, "--max-variants", "50",
                                                       "--profile", "1", "--judge-target", target, "--judge-delay-ms", delay]}).to_string()
    }

    /// The server reading commands as a test sends them (end of input stops every turn, so a test keeps it open).
    fn live(receiver: std::sync::mpsc::Receiver<String>, out: &Out) -> thread::JoinHandle<i32> {
        struct Feed(std::sync::mpsc::Receiver<String>, Vec<u8>);
        impl std::io::Read for Feed {
            fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
                if self.1.is_empty() {
                    match self.0.recv() {
                        Ok(line) => self.1 = (line + "\n").into_bytes(),
                        Err(_) => return Ok(0),
                    }
                }
                let n = buf.len().min(self.1.len());
                buf[..n].copy_from_slice(&self.1[..n]);
                self.1.drain(..n);
                Ok(n)
            }
        }
        let server_out = Arc::clone(&out);
        thread::spawn(move || serve_on(std::io::BufReader::new(Feed(receiver, Vec::new())), &server_out))
    }

    fn wait_for(bytes: &Arc<Mutex<Vec<u8>>>, ident: u64) {
        let asked = Instant::now();
        while !lines(bytes).iter().any(|e| e["type"] == "ended" && e["ident"] == ident) {
            assert!(asked.elapsed() < Duration::from_secs(10), "turn {ident} did not end");
            thread::sleep(Duration::from_millis(20));
        }
    }

    #[test]
    fn help_names_the_turn_command_so_the_app_can_probe_for_it() {
        assert!(USAGE.contains("\"turn\"") && USAGE.contains("\"frontier\"") && USAGE.contains("\"weights\"") && USAGE.contains("\"judge_reply\""));
        assert!(USAGE.contains("\"judge_score\"") && USAGE.contains("\"judge_batch\"") && USAGE.contains("\"judge_evict\""));
    }

    #[test]
    fn judge_score_and_judge_batch_decline_missing_plans_and_reply_with_ident() {
        let (out, bytes) = capture();
        let (sender, receiver) = std::sync::mpsc::channel::<String>();
        let server = live(receiver, &out);
        sender.send(json!({"cmd": "judge_score", "ident": 90, "plan": "/nonexistent/plan.json", "source": "int f(void) { return 0; }", "detail": true}).to_string()).unwrap();
        sender.send(json!({"cmd": "judge_batch", "ident": 91, "workers": 2, "jobs": [
            {"id": 0, "plan": "/nonexistent/plan.json", "source": "int a;"},
            {"id": 1, "source": "int b;"}
        ]}).to_string()).unwrap();
        sender.send(json!({"cmd": "judge_evict", "plans": ["/nonexistent/plan.json"]}).to_string()).unwrap();
        let asked = Instant::now();
        loop {
            let events = lines(&bytes);
            let got_score = events.iter().any(|e| e["type"] == "judge_score" && e["ident"] == 90);
            let got_batch = events.iter().any(|e| e["type"] == "judge_batch" && e["ident"] == 91);
            if got_score && got_batch {
                break;
            }
            assert!(asked.elapsed() < Duration::from_secs(5), "timed out waiting for judge_score/judge_batch: {events:?}");
            thread::sleep(Duration::from_millis(10));
        }
        drop(sender);
        server.join().unwrap();
        let events = lines(&bytes);
        let score_ev = events.iter().find(|e| e["type"] == "judge_score" && e["ident"] == 90).unwrap();
        assert_eq!(score_ev["result"], "declined");
        let batch_ev = events.iter().find(|e| e["type"] == "judge_batch" && e["ident"] == 91).unwrap();
        let results = batch_ev["results"].as_array().unwrap();
        assert_eq!(results.len(), 2);
        assert!(results.iter().all(|r| r["result"] == "declined"));
    }

    #[test]
    fn parallel_turns_each_end_with_their_own_done_and_ended() {
        let (db, target) = project("parallel");
        let (out, bytes) = capture();
        let (sender, receiver) = std::sync::mpsc::channel::<String>();
        let server = live(receiver, &out);
        sender.send(turn(1, &db, &target, "1", "0")).unwrap();
        sender.send(turn(2, &db, &target, "1", "0")).unwrap();
        wait_for(&bytes, 1);
        wait_for(&bytes, 2);
        drop(sender);
        server.join().unwrap();
        let events = lines(&bytes);
        for ident in [1, 2] {
            let own: Vec<&Value> = events.iter().filter(|e| e["ident"] == ident).collect();
            assert_eq!(own.first().unwrap()["type"], "start", "{own:?}");
            let done = own.iter().position(|e| e["type"] == "done").expect("a done");
            let ended = own.iter().position(|e| e["type"] == "ended").expect("an ended");
            assert!(done < ended);
            assert_eq!(own[done]["reason"], "match");
        }
    }

    #[test]
    fn stop_ends_a_slow_turn_promptly_and_other_commands_keep_working() {
        let (db, target) = project("stop");
        let (out, bytes) = capture();
        let (sender, receiver) = std::sync::mpsc::channel::<String>();
        let server = live(receiver, &out);
        sender.send(turn(7, &db, &target, "5", "400")).unwrap();
        thread::sleep(Duration::from_millis(300));
        let request = json!({"width": 2, "nodes": []});
        sender.send(json!({"cmd": "frontier", "ident": 8, "request": request}).to_string()).unwrap();
        let asked = Instant::now();
        sender.send(json!({"cmd": "stop", "ident": 7}).to_string()).unwrap();
        wait_for(&bytes, 7);
        assert!(asked.elapsed() < Duration::from_secs(5), "the stop was not answered promptly");
        let events = lines(&bytes);
        assert!(events.iter().any(|e| e["type"] == "done" && e["ident"] == 7 && e["reason"] == "stopped"), "{events:?}");
        assert!(events.iter().any(|e| e["type"] == "frontier" && e["ident"] == 8 && e["selected_indices"].is_array()), "{events:?}");
        drop(sender);
        server.join().unwrap();
    }

    #[test]
    fn a_bad_turn_says_why_and_ends_without_taking_the_process() {
        let (out, bytes) = capture();
        let input = json!({"cmd": "turn", "ident": 3, "args": ["--nonsense"]}).to_string()
            + "\n" + &json!({"cmd": "frontier", "ident": 4, "request": {"nodes": 5}}).to_string() + "\n";
        serve_on(std::io::Cursor::new(input), &out);
        let events = lines(&bytes);
        assert!(events.iter().any(|e| e["type"] == "done" && e["ident"] == 3 && e["reason"] == "error"));
        assert!(events.iter().any(|e| e["type"] == "ended" && e["ident"] == 3 && e["code"] == 1));
        assert!(events.iter().any(|e| e["type"] == "frontier" && e["ident"] == 4 && e["error"].is_string()));
    }

    #[test]
    fn parallel_host_judge_turns_match_without_spawning_judge_subprocesses() {
        let (db, _) = project("host-judge-parallel");
        let (out, bytes) = capture();
        let (sender, receiver) = std::sync::mpsc::channel::<String>();
        let server = live(receiver, &out);
        // Deliberately pass a bogus --judge-argv (and no --judge-target): if Rust tried to spawn a subprocess it would fail.
        let bogus_argv = json!(["/nonexistent/py-deep-judge"]).to_string();
        for ident in [10u64, 11u64] {
            let cmd = json!({
                "cmd": "turn", "ident": ident, "host_judge": true,
                "args": ["--project-db", db, "--function", "1", "--minutes", "1", "--max-variants", "50",
                         "--profile", "1", "--workers", "2", "--judge-argv", bogus_argv]
            });
            sender.send(cmd.to_string()).unwrap();
        }
        // Pump judge requests from `bytes` and reply over `sender` until both turns end.
        let mut seen = 0usize;
        let mut judged = 0usize;
        let asked = Instant::now();
        let target_lines: Vec<&str> = TARGET.split('\n').collect();
        loop {
            let all = lines(&bytes);
            while seen < all.len() {
                let event = &all[seen];
                seen += 1;
                if event["type"] == "judge" {
                    judged += 1;
                    let src = event["source"].as_str().unwrap_or("");
                    let src_lines: Vec<&str> = src.split('\n').collect();
                    let longest = src_lines.len().max(target_lines.len());
                    let diff = (0..longest).filter(|i| src_lines.get(*i) != target_lines.get(*i)).count();
                    let reply = json!({
                        "cmd": "judge_reply",
                        "ident": event["ident"],
                        "req_id": event["req_id"],
                        "reply": {"score": (diff as i64) * 10, "matched": diff == 0}
                    });
                    sender.send(reply.to_string()).unwrap();
                }
            }
            let done_10 = all.iter().any(|e| e["type"] == "ended" && e["ident"] == 10);
            let done_11 = all.iter().any(|e| e["type"] == "ended" && e["ident"] == 11);
            if done_10 && done_11 {
                break;
            }
            assert!(asked.elapsed() < Duration::from_secs(10), "host judge turns did not finish");
            thread::sleep(Duration::from_millis(5));
        }
        drop(sender);
        server.join().unwrap();
        assert!(judged >= 2, "expected host judge requests");
        let events = lines(&bytes);
        for ident in [10, 11] {
            let own: Vec<&Value> = events.iter().filter(|e| e["ident"] == ident).collect();
            let done = own.iter().find(|e| e["type"] == "done").expect("a done");
            assert_eq!(done["reason"], "match", "{own:?}");
        }
    }

    #[test]
    fn host_judge_fatal_ends_turn_and_shutdown_unblocks_waiting_judge() {
        let (db, _) = project("host-judge-fatal");
        let (out, bytes) = capture();
        let (sender, receiver) = std::sync::mpsc::channel::<String>();
        let server = live(receiver, &out);
        let cmd = json!({
            "cmd": "turn", "ident": 20, "host_judge": true,
            "args": ["--project-db", db, "--function", "1", "--minutes", "1", "--max-variants", "50", "--profile", "1", "--workers", "1"]
        });
        sender.send(cmd.to_string()).unwrap();
        // Wait for the first judge request and reply with fatal.
        let asked = Instant::now();
        loop {
            let all = lines(&bytes);
            if let Some(req) = all.iter().find(|e| e["type"] == "judge" && e["ident"] == 20) {
                let reply = json!({
                    "cmd": "judge_reply", "ident": 20, "req_id": req["req_id"],
                    "reply": {"score": Value::Null, "matched": false, "fatal": "f is matched, not open any more"}
                });
                sender.send(reply.to_string()).unwrap();
                break;
            }
            assert!(asked.elapsed() < Duration::from_secs(5));
            thread::sleep(Duration::from_millis(5));
        }
        wait_for(&bytes, 20);
        let events = lines(&bytes);
        assert!(events.iter().any(|e| e["type"] == "done" && e["ident"] == 20 && e["reason"] == "error"
            && e["message"].as_str().unwrap_or("").contains("not open")));
        assert!(events.iter().any(|e| e["type"] == "ended" && e["ident"] == 20 && e["code"] == 1));

        // Now start a second turn whose judge request is NEVER answered, then send shutdown: must unblock promptly.
        let cmd2 = json!({
            "cmd": "turn", "ident": 21, "host_judge": true,
            "args": ["--project-db", db, "--function", "1", "--minutes", "1", "--max-variants", "50", "--profile", "1", "--workers", "1"]
        });
        sender.send(cmd2.to_string()).unwrap();
        let asked = Instant::now();
        while !lines(&bytes).iter().any(|e| e["type"] == "judge" && e["ident"] == 21) {
            assert!(asked.elapsed() < Duration::from_secs(5));
            thread::sleep(Duration::from_millis(5));
        }
        let closing = Instant::now();
        sender.send(json!({"cmd": "shutdown"}).to_string()).unwrap();
        drop(sender);
        server.join().unwrap();
        assert!(closing.elapsed() < Duration::from_secs(3), "shutdown waited too long on blocked host judge");
    }

    #[test]
    fn host_judge_records_and_parity_round_trip() {
        let (out, bytes) = capture();
        let replies = Arc::new(Mutex::new(HostReplies::default()));
        let judge = HostJudge::new(42, Arc::clone(&out), Arc::clone(&replies));
        judge.parity("int f() {}", 10, Some(10));
        let replies_bg = Arc::clone(&replies);
        let bytes_bg = Arc::clone(&bytes);
        let responder = thread::spawn(move || {
            let asked = Instant::now();
            loop {
                let all = lines(&bytes_bg);
                if let Some(req) = all.iter().find(|e| e["type"] == "records" && e["ident"] == 42) {
                    let req_id = req["req_id"].as_u64().unwrap();
                    replies_bg.lock().unwrap().deliver(42, req_id, json!({"cmd": "records", "written": 2}));
                    return;
                }
                assert!(asked.elapsed() < Duration::from_secs(5));
                thread::sleep(Duration::from_millis(5));
            }
        });
        let items = vec![json!({"source": "a"}), json!({"source": "b"})];
        let mut bases = serde_json::Map::new();
        bases.insert("k".into(), json!("base"));
        assert_eq!(judge.records(&items, &bases), 2);
        responder.join().unwrap();
        let all = lines(&bytes);
        assert!(all.iter().any(|e| e["type"] == "parity" && e["ident"] == 42 && e["native"] == 10 && e["app"] == 10));
    }

    #[test]
    fn rss_command_and_ended_events_report_resident_memory() {
        #[cfg(any(target_os = "macos", target_os = "linux"))]
        assert!(current_rss_bytes().is_some_and(|b| b > 1024 * 1024), "expected positive RSS on macOS/Linux");
        let (db, target) = project("rss");
        let (out, bytes) = capture();
        let input = format!(
            "{}\n{}\n",
            json!({"cmd": "rss", "ident": 55}),
            turn(56, &db, &target, "1", "0"),
        );
        serve_on(std::io::Cursor::new(input), &out);
        let events = lines(&bytes);
        let rss_ev = events.iter().find(|e| e["type"] == "rss" && e["ident"] == 55).expect("rss reply");
        let ended_ev = events.iter().find(|e| e["type"] == "ended" && e["ident"] == 56).expect("ended event");
        #[cfg(any(target_os = "macos", target_os = "linux"))]
        {
            assert!(rss_ev["rss_bytes"].as_u64().is_some_and(|b| b > 0), "{rss_ev}");
            assert!(ended_ev["rss_bytes"].as_u64().is_some_and(|b| b > 0), "{ended_ev}");
        }
        #[cfg(not(any(target_os = "macos", target_os = "linux")))]
        {
            let _ = (rss_ev, ended_ev);
        }
    }

    #[test]
    fn queued_out_never_blocks_serve_on_when_stdout_is_stalled() {
        struct BlockedSink {
            entered: Arc<AtomicBool>,
            release: Arc<AtomicBool>,
            buf: Arc<Mutex<Vec<u8>>>,
        }
        impl Write for BlockedSink {
            fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
                self.entered.store(true, Ordering::SeqCst);
                while !self.release.load(Ordering::SeqCst) {
                    thread::sleep(Duration::from_millis(5));
                }
                self.buf.lock().unwrap().extend_from_slice(bytes);
                Ok(bytes.len())
            }
            fn flush(&mut self) -> std::io::Result<()> {
                Ok(())
            }
        }
        let entered = Arc::new(AtomicBool::new(false));
        let release = Arc::new(AtomicBool::new(false));
        let buf = Arc::new(Mutex::new(Vec::new()));
        let (out, writer) = queued_out(Box::new(BlockedSink {
            entered: Arc::clone(&entered),
            release: Arc::clone(&release),
            buf: Arc::clone(&buf),
        }));
        let input = format!("{}\n{}\n{}\n", json!({"cmd": "rss", "ident": 1}), json!({"cmd": "rss", "ident": 2}), json!({"cmd": "shutdown"}));
        let started = Instant::now();
        assert_eq!(serve_on(std::io::Cursor::new(input), &out), 0);
        assert!(started.elapsed() < Duration::from_secs(2), "serve_on must not block on stalled stdout");
        drop(out);
        release.store(true, Ordering::SeqCst);
        writer.join().unwrap();
        let events = lines(&buf);
        assert_eq!(events.len(), 2);
        assert!(events.iter().any(|e| e["type"] == "rss" && e["ident"] == 1));
        assert!(events.iter().any(|e| e["type"] == "rss" && e["ident"] == 2));
    }
}
