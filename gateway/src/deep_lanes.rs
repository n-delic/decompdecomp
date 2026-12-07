//! `decomp-mcp-gateway deep-lanes`: one long-lived process that runs many Deep Permuter searches (`deep-permute` turns) at once,
//! each on its own thread, and answers the Python search's frontier picks in-process.
//!
//! Before this, every function a pass searched in Rust started its own `deep-permute` process, and every frontier pick of the
//! Python search started a `deep-frontier` process: in a pass on an N64 game the lanes spent about 520 CPU seconds starting
//! `deep-frontier` alone (forking from a large Python process is costly). The app (app/rust_permuter.py, `LaneServer`) starts
//! this once per process and sends it turns over a pipe.
//!
//! Protocol, one JSON object per line.
//!   stdin   {"cmd":"turn","ident":N,"args":[the deep-permute arguments]}   start a search on its own thread
//!           {"cmd":"stop","ident":N}                                       stop that search (it saves what it verified, says done)
//!           {"cmd":"frontier","ident":N,"request":{select_frontier JSON}}  pick the beam (deep_frontier.rs), answered at once
//!           {"cmd":"weights","ident":N,"db":..,"profile":..,"focus":..}   the adaptive repair weights (adaptive.rs), answered at once
//!           {"cmd":"adaptive_record","db":..,"profile":..,"focus":..,"family":..,"counts":[5]}   a trial's outcome, no answer
//!           {"cmd":"generate","ident":N,"request":{"calls":[..]}}         proposal calls on decomp-repair's Rust (deep_generate.rs),
//!                                                                          answered on their own thread
//!           {"cmd":"shutdown"}  (or end of input)                          stop every search, wait for them, exit
//!   stdout  every line a turn's search writes (deep-permute's protocol), with "ident" added
//!           {"type":"ended","ident":N,"code":C}                           the turn's thread finished (always after its `done`)
//!           {"type":"frontier","ident":N,"selected_indices":[..]} or {"type":"frontier","ident":N,"error":"..."}
//!           {"type":"weights","ident":N,"factors":{family: factor}} or {"type":"weights","ident":N,"error":"..."}
//!           {"type":"generate","ident":N,"results":[{"value":[..]} | {"unsupported":".."}],"ms":T} or {"type":"generate","ident":N,"unsupported":".."}
//! A turn is exactly `deep-permute` with those arguments (same engine, judges, records and saves): only the process is shared.
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, Write};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use crate::deep_permute::Out;

const USAGE: &str = "usage: decomp-mcp-gateway deep-lanes   (stdin: {\"cmd\":\"turn\",\"ident\":N,\"args\":[deep-permute arguments]} | \
{\"cmd\":\"stop\",\"ident\":N} | {\"cmd\":\"frontier\",\"ident\":N,\"request\":{..}} | {\"cmd\":\"weights\",..} | {\"cmd\":\"generate\",\"ident\":N,\"request\":{..}} | {\"cmd\":\"adaptive_record\",..} | {\"cmd\":\"shutdown\"}; stdout: deep-permute's events with \"ident\", \
{\"type\":\"ended\"}, {\"type\":\"frontier\"})";
/// How long a shutdown waits for searches to save and say `done` before the process exits anyway.
const SHUTDOWN_GRACE: Duration = Duration::from_secs(10);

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

/// What the process's default engine library is (`deep-permute`'s serve reads it the same way).
fn with_engine_default(mut args: Vec<String>) -> Vec<String> {
    if !args.iter().any(|a| a == "--engine-lib") {
        if let Some(path) = std::env::var("DECOMP_REPAIR_ENGINE_LIB").ok().filter(|text| !text.is_empty()) {
            args.extend(["--engine-lib".to_string(), path]);
        }
    }
    args
}

fn start_turn(turns: &Arc<Mutex<Turns>>, out: &Out, ident: u64, args: Vec<String>) {
    let stop = Arc::new(AtomicBool::new(false));
    let tagged: Out = Arc::new(Mutex::new(Box::new(Tagged { ident, shared: Arc::clone(out), pending: Vec::new() })));
    let shared = Arc::clone(out);
    let registry = Arc::clone(turns);
    let flag = Arc::clone(&stop);
    let handle = thread::Builder::new().name(format!("deep-lane-{ident}")).spawn(move || {
        let code = crate::deep_permute::run(&with_engine_default(args), &tagged, &flag);
        let _ = tagged.lock().unwrap().flush();
        registry.lock().unwrap().stops.remove(&ident);
        write_line(&shared, &json!({"type": "ended", "ident": ident, "code": code}));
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

/// Read commands from `input` until shutdown or its end, then stop every turn and wait (up to the grace) for them.
pub fn serve_on(input: impl BufRead, out: &Out) -> i32 {
    let turns = Arc::new(Mutex::new(Turns::default()));
    let adaptive = crate::adaptive::Store::default();
    for line in input.lines() {
        let Ok(line) = line else { break };
        let Ok(command) = serde_json::from_str::<Value>(line.trim()) else { continue };
        let ident = command["ident"].as_u64().unwrap_or(0);
        match command["cmd"].as_str() {
            Some("turn") => {
                let args = command["args"].as_array().map(|items| items.iter().filter_map(|a| a.as_str().map(str::to_string)).collect()).unwrap_or_default();
                start_turn(&turns, out, ident, args);
            }
            Some("stop") => {
                if let Some(stop) = turns.lock().unwrap().stops.get(&ident) {
                    stop.store(true, Ordering::Relaxed);
                }
            }
            Some("frontier") => frontier(out, ident, &command["request"]),
            Some("weights") => write_line(out, &adaptive.answer(&command)),
            Some("adaptive_record") => adaptive.record(&command),
            Some("generate") => generate(out, ident, command["request"].clone()),
            Some("shutdown") => break,
            _ => {}
        }
    }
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

pub fn serve(args: &[String]) -> i32 {
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!("{USAGE}");
        return 0;
    }
    let out: Out = Arc::new(Mutex::new(Box::new(std::io::stdout())));
    let code = serve_on(std::io::stdin().lock(), &out);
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
        assert!(USAGE.contains("\"turn\"") && USAGE.contains("\"frontier\"") && USAGE.contains("\"weights\""));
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
}
