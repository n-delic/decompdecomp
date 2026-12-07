//! The Deep Permuter's real search engine: decomp-repair's `search::Searcher`, driven through its C ABI.
//!
//! The gateway builds offline with no git or crates.io dependency on the library, so the engine is loaded at run time: the app
//! points `--engine-lib` (or `DECOMP_REPAIR_ENGINE_LIB`) at `libdecomprepair_core.{dylib,so}`, the file app/native_library.py
//! builds from the pinned decomp-repair source and installs next to the `decomprepair` package. Without a path, or when the file
//! does not load or lacks the `decomprepair_search_*` entry points (an older library), `deep_permute` keeps its stand-in engine
//! and says why in the `start` event (`engine`, `engine_fallback`).
//!
//! The contract of the library (docs/INTERFACE.md, "The search engine") that this adapter keeps:
//! * every candidate handed out is reported, a lost one with no score (`abandon`): the engine waits for all reports of a source;
//! * `next_batch` may return fewer candidates, or none, while it needs reports; only an empty batch with `done` means finished;
//! * the library reads no clock, so the budgets and Stop belong to the caller (`deep_permute::search`);
//! * the random C rewriter and `LineGroups` need a C parser: they are named in `handoff()` for the caller to run elsewhere.

use crate::deep_permute::{Candidate, Config, SearchEngine, Stats};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};

/// What the engine needs beyond `Config` (the source, the name, the seed).
#[derive(Clone, Debug, Default)]
pub struct EngineOptions {
    pub max_candidates: u64,
    pub minutes_hint: f64,
    /// Earlier passes that left the function unimproved (`deep_frontier::stalled_passes`): the pair search widens with each.
    pub stalled_passes: i64,
    /// `[index, count]`: of several searches on one function, this one tries only the candidates whose id is `index` modulo `count`.
    pub shard: Option<(u64, u64)>,
    /// How many candidates are out at once (the dispatcher's capacity): the library applies reports in hand-out order and proposes from
    /// the state after the reports this many places back, so the candidates do not depend on which judge answers first. 0: the library's own.
    pub window: usize,
    /// A JSON object merged into the library's configuration: `arch`, `header`, `asm`, `flags`, `callees`, `words`, `tables`.
    pub context: Option<Value>,
    /// The library's search profile: `None` (its default) or `all_repairs` (every known repair once per function, no random rewriting).
    pub profile: Option<String>,
}

#[cfg(unix)]
mod dl {
    use std::ffi::{c_char, c_int, c_void};

    #[cfg_attr(target_os = "linux", link(name = "dl"))]
    extern "C" {
        pub fn dlopen(path: *const c_char, flags: c_int) -> *mut c_void;
        pub fn dlsym(handle: *mut c_void, symbol: *const c_char) -> *mut c_void;
        pub fn dlerror() -> *const c_char;
    }
    pub const RTLD_NOW: c_int = 2;
}

type NewFn = unsafe extern "C" fn(*const u8, usize, *mut usize) -> *mut u8;
type NextFn = unsafe extern "C" fn(usize, usize, *mut usize) -> *mut u8;
type ReportFn = unsafe extern "C" fn(usize, *const u8, usize, *mut usize) -> *mut u8;
type DropFn = unsafe extern "C" fn(usize);
type FreeFn = unsafe extern "C" fn(*mut u8, usize);

#[derive(Clone, Copy)]
struct Entry {
    new: NewFn,
    next: NextFn,
    report: ReportFn,
    drop_handle: DropFn,
    free: FreeFn,
}

#[cfg(unix)]
fn load_uncached(path: &str) -> Result<Entry, String> {
    use std::ffi::{CStr, CString};
    let c_path = CString::new(path).map_err(|_| "the engine library path has a NUL byte".to_string())?;
    // SAFETY: dlopen/dlsym are called with NUL-terminated strings; the library is never closed, so the symbols stay valid.
    unsafe {
        let handle = dl::dlopen(c_path.as_ptr(), dl::RTLD_NOW);
        if handle.is_null() {
            let why = dl::dlerror();
            let why = if why.is_null() { String::new() } else { CStr::from_ptr(why).to_string_lossy().into_owned() };
            return Err(format!("cannot load the engine library {path}: {why}"));
        }
        let symbol = |name: &str| -> Result<*mut std::ffi::c_void, String> {
            let c_name = CString::new(name).unwrap();
            let found = dl::dlsym(handle, c_name.as_ptr());
            if found.is_null() { Err(format!("{path} has no {name}: it is not a decomp-repair library with the search engine")) } else { Ok(found) }
        };
        Ok(Entry {
            new: std::mem::transmute::<*mut std::ffi::c_void, NewFn>(symbol("decomprepair_search_new_json")?),
            next: std::mem::transmute::<*mut std::ffi::c_void, NextFn>(symbol("decomprepair_search_next_json")?),
            report: std::mem::transmute::<*mut std::ffi::c_void, ReportFn>(symbol("decomprepair_search_report_json")?),
            drop_handle: std::mem::transmute::<*mut std::ffi::c_void, DropFn>(symbol("decomprepair_search_free")?),
            free: std::mem::transmute::<*mut std::ffi::c_void, FreeFn>(symbol("decomprepair_free")?),
        })
    }
}

#[cfg(not(unix))]
fn load_uncached(path: &str) -> Result<Entry, String> {
    Err(format!("loading the engine library {path} is not supported on this platform yet"))
}

/// The search-engine entry points for `path`, loaded once per process so `dlopen` is not repeated on every turn.
fn load(path: &str) -> Result<Entry, String> {
    static LOADED: OnceLock<Mutex<HashMap<String, Result<Entry, String>>>> = OnceLock::new();
    let mut loaded = LOADED.get_or_init(Default::default).lock().unwrap();
    loaded.entry(path.to_string()).or_insert_with(|| load_uncached(path)).clone()
}

type DispatchFn = unsafe extern "C" fn(*const u8, usize, *const u8, usize, *mut usize) -> *mut u8;

#[cfg(unix)]
fn load_dispatch_uncached(path: &str) -> Result<(DispatchFn, FreeFn), String> {
    use std::ffi::{CStr, CString};
    let c_path = CString::new(path).map_err(|_| "the engine library path has a NUL byte".to_string())?;
    // SAFETY: as `load`; the library is never closed.
    unsafe {
        let handle = dl::dlopen(c_path.as_ptr(), dl::RTLD_NOW);
        if handle.is_null() {
            let why = dl::dlerror();
            let why = if why.is_null() { String::new() } else { CStr::from_ptr(why).to_string_lossy().into_owned() };
            return Err(format!("cannot load the engine library {path}: {why}"));
        }
        let symbol = |name: &str| -> Result<*mut std::ffi::c_void, String> {
            let c_name = CString::new(name).unwrap();
            let found = dl::dlsym(handle, c_name.as_ptr());
            if found.is_null() { Err(format!("{path} has no {name}")) } else { Ok(found) }
        };
        Ok((
            std::mem::transmute::<*mut std::ffi::c_void, DispatchFn>(symbol("decomprepair_dispatch_json")?),
            std::mem::transmute::<*mut std::ffi::c_void, FreeFn>(symbol("decomprepair_free")?),
        ))
    }
}

#[cfg(not(unix))]
fn load_dispatch_uncached(path: &str) -> Result<(DispatchFn, FreeFn), String> {
    Err(format!("loading the engine library {path} is not supported on this platform yet"))
}

/// The dispatch entry points for `path`, loaded once per process.
fn load_dispatch(path: &str) -> Result<(DispatchFn, FreeFn), String> {
    static LOADED: OnceLock<Mutex<HashMap<String, Result<(DispatchFn, FreeFn), String>>>> = OnceLock::new();
    let mut loaded = LOADED.get_or_init(Default::default).lock().unwrap();
    loaded.entry(path.to_string()).or_insert_with(|| load_dispatch_uncached(path)).clone()
}

/// One argument in the library's wire format (its docs/INTERFACE.md): text `u:` with its escapes, numbers, `1`/`0`, `none`, `[a,b]`.
pub fn encode(value: &Value) -> String {
    match value {
        Value::Null => "none".into(),
        Value::Bool(flag) => if *flag { "1".into() } else { "0".into() },
        Value::Number(number) => number.to_string(),
        Value::String(text) => {
            let mut out = String::with_capacity(text.len() + 2);
            out.push_str("u:");
            for c in text.chars() {
                match c {
                    '\\' => out.push_str("\\\\"),
                    '\t' => out.push_str("\\T"),
                    '\n' => out.push_str("\\N"),
                    ',' => out.push_str("\\C"),
                    '[' => out.push_str("\\L"),
                    ']' => out.push_str("\\R"),
                    '(' => out.push_str("\\P"),
                    ')' => out.push_str("\\Q"),
                    '=' => out.push_str("\\E"),
                    '{' => out.push_str("\\B"),
                    '}' => out.push_str("\\D"),
                    c => out.push(c),
                }
            }
            out
        }
        Value::Array(items) => format!("[{}]", items.iter().map(encode).collect::<Vec<_>>().join(",")),
        Value::Object(map) => format!("[{}]", map.iter().map(|(k, v)| format!("[{},{}]", encode(&Value::String(k.clone())), encode(v))).collect::<Vec<_>>().join(",")),
    }
}

/// `module.function(args)` in the library (`decomprepair_dispatch_json`), answered as JSON; `Ok(Value::Null)` when it has no answer.
pub fn dispatch(library: &str, name: &str, args: &[Value]) -> Result<Value, String> {
    let (call, free) = load_dispatch(library)?;
    let wire = args.iter().map(encode).collect::<Vec<_>>().join("\t");
    let mut length = 0usize;
    // SAFETY: both buffers are valid for their lengths; the answer is freed with the library's own `decomprepair_free`.
    let pointer = unsafe { call(name.as_ptr(), name.len(), wire.as_ptr(), wire.len(), &mut length) };
    if pointer.is_null() {
        return Ok(Value::Null);
    }
    let text = unsafe { std::slice::from_raw_parts(pointer, length) }.to_vec();
    unsafe { free(pointer, length) };
    serde_json::from_slice(&text).map_err(|error| format!("the library's answer to {name} is not JSON: {error}"))
}

/// `[(family, source)]` from a repair call's answer (`[{"t": [family, source]}, ...]`); anything else gives none.
pub fn pairs(answer: &Value) -> Vec<(String, String)> {
    answer.as_array().map(|items| items.iter().filter_map(|item| {
        let pair = item.get("t").unwrap_or(item).as_array()?;
        Some((pair.first()?.as_str()?.to_string(), pair.get(1)?.as_str()?.to_string()))
    }).collect()).unwrap_or_default()
}

fn hex(id: u64) -> String {
    format!("{id:016x}")
}

fn unhex(value: &Value) -> Option<u64> {
    u64::from_str_radix(value.as_str()?, 16).ok()
}

pub struct RustEngine {
    entry: Entry,
    handle: usize,
    finished: bool,
    best: Option<(u64, i64)>,
    best_source: Option<String>,
    handoff: Vec<String>,
    proposed: u64,
    reported: u64,
    /// Reports the library did not know (an id it had not handed out, or reported twice): a bug in the caller if not zero.
    pub unknown: u64,
}

impl RustEngine {
    /// Load `library` and start a search. Any failure is a sentence, and the caller keeps its stand-in engine.
    pub fn open(library: &str, config: &Config, options: &EngineOptions) -> Result<RustEngine, String> {
        let entry = load(library)?;
        let mut request = json!({
            "source": config.source, "name": config.name, "seed": config.seed,
            "max_candidates": options.max_candidates.max(1), "minutes_hint": options.minutes_hint,
            "stalled_passes": options.stalled_passes.max(0),
        });
        if let Some(profile) = &options.profile {
            request["profile"] = json!(profile);
        }
        if let Some((index, count)) = options.shard {
            request["shard"] = json!([index, count]);
        }
        if options.window > 0 {
            request["window"] = json!(options.window);
        }
        if let Some(Value::Object(context)) = &options.context {
            for (key, value) in context {
                if !["source", "name", "seed", "max_candidates", "stalled_passes", "shard", "profile", "window"].contains(&key.as_str()) {
                    request[key.as_str()] = value.clone();
                }
            }
        }
        let body = request.to_string();
        let answer = Self::call(&entry, |out| unsafe { (entry.new)(body.as_ptr(), body.len(), out) })?;
        if let Some(error) = answer.get("error") {
            return Err(format!("the search engine refused the configuration: {}", error.as_str().unwrap_or("?")));
        }
        let handle = answer.get("handle").and_then(Value::as_u64).ok_or_else(|| "the search engine gave no handle".to_string())? as usize;
        Ok(RustEngine { entry, handle, finished: false, best: None, best_source: None, handoff: vec![], proposed: 0, reported: 0, unknown: 0 })
    }

    fn call(entry: &Entry, run: impl FnOnce(*mut usize) -> *mut u8) -> Result<Value, String> {
        let mut length = 0usize;
        let pointer = run(&mut length);
        if pointer.is_null() {
            return Err("the search engine returned nothing".into());
        }
        // SAFETY: the library returned `length` bytes at `pointer`, which stay valid until `free`.
        let text = unsafe { std::slice::from_raw_parts(pointer, length) }.to_vec();
        unsafe { (entry.free)(pointer, length) };
        serde_json::from_slice(&text).map_err(|error| format!("the search engine's answer is not JSON: {error}"))
    }

    fn note(&mut self, answer: &Value) {
        if answer.get("done").and_then(Value::as_bool) == Some(true) {
            self.finished = true;
        }
        if let Some(best) = answer.get("best").filter(|best| best.is_object()) {
            if let (Some(id), Some(score)) = (unhex(&best["id"]), best["score"].as_i64()) {
                self.best = Some((id, score));
            }
        }
        if let Some(text) = answer.get("best_source").and_then(Value::as_str) {
            self.best_source = Some(text.to_string());
        }
        if let Some(list) = answer.get("handoff").and_then(Value::as_array) {
            self.handoff = list.iter().filter_map(|item| item.as_str().map(str::to_string)).collect();
        }
        if let Some(count) = answer.get("unknown").and_then(Value::as_array) {
            self.unknown += count.len() as u64;
        } else if let Some(count) = answer.get("unknown").and_then(Value::as_u64) {
            self.unknown += count;
        }
        if let Some(score) = answer.pointer("/stats/best_score").and_then(Value::as_i64) {
            if self.best.map_or(true, |(_, current)| score < current) {
                self.best = Some((self.best.map_or(0, |(id, _)| id), score));
            }
        }
    }
}

impl Drop for RustEngine {
    fn drop(&mut self) {
        // SAFETY: the handle was made by `decomprepair_search_new_json` and is freed once.
        unsafe { (self.entry.drop_handle)(self.handle) };
    }
}

impl SearchEngine for RustEngine {
    fn next_batch(&mut self, n: usize) -> Vec<Candidate> {
        let entry = self.entry;
        let handle = self.handle;
        let Ok(answer) = Self::call(&entry, |out| unsafe { (entry.next)(handle, n, out) }) else {
            self.finished = true; // an engine that cannot answer has nothing more to give
            return vec![];
        };
        self.note(&answer);
        let batch: Vec<Candidate> = answer
            .get("candidates")
            .and_then(Value::as_array)
            .map(|list| {
                list.iter()
                    .filter_map(|item| {
                        Some(Candidate {
                            id: unhex(&item["id"])?,
                            family: item["family"].as_str()?.to_string(),
                            source: item["source"].as_str()?.to_string(),
                            parent: unhex(&item["parent"]),
                        })
                    })
                    .collect()
            })
            .unwrap_or_default();
        self.proposed += batch.len() as u64;
        batch
    }

    fn report(&mut self, id: u64, score: Option<i64>, matched: bool) {
        self.report_rows(id, score, matched, None);
    }

    fn report_rows(&mut self, id: u64, score: Option<i64>, matched: bool, rows: Option<Vec<[String; 3]>>) {
        self.report_output(id, score, matched, rows, None);
    }

    fn report_output(&mut self, id: u64, score: Option<i64>, matched: bool, rows: Option<Vec<[String; 3]>>, output: Option<String>) {
        let mut report = json!({"id": hex(id), "score": score, "matched": matched});
        if let Some(rows) = rows.filter(|rows| !rows.is_empty()) {
            report["rows"] = json!(rows);
        }
        if let Some(output) = output {
            report["output"] = json!(output); // what the candidate compiled to: the library's `feedback` compares it for equality
        }
        let body = report.to_string();
        let entry = self.entry;
        let handle = self.handle;
        self.reported += 1;
        if let Ok(answer) = Self::call(&entry, |out| unsafe { (entry.report)(handle, body.as_ptr(), body.len(), out) }) {
            self.note(&answer);
        }
    }

    fn done(&self) -> bool {
        self.finished
    }

    fn best(&self) -> Option<(u64, i64)> {
        self.best
    }

    fn stats(&self) -> Stats {
        Stats { proposed: self.proposed, reported: self.reported }
    }

    fn handoff(&self) -> Vec<String> {
        self.handoff.clone()
    }

    fn best_source(&self) -> Option<String> {
        self.best_source.clone()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::deep_permute::{Candidate, Config};

    const BASE: &str = "int f(int a) {\n    int x;\n    x = a + 1;\n    g(x);\n    h(a);\n    return x;\n}\n";
    const TARGET: &str = "int f(int a) {\n    int x;\n    g(x);\n    x = a + 1;\n    h(a);\n    return x;\n}\n";

    fn config() -> Config {
        Config { source: BASE.to_string(), name: "f".into(), seed: 1, width_scale: 1.0 }
    }

    /// The library built from the pinned decomp-repair ref, when the test run has one (DECOMP_REPAIR_ENGINE_LIB): the tests that need
    /// it skip otherwise, as the app's tests skip without a compiler.
    fn library() -> Option<String> {
        std::env::var("DECOMP_REPAIR_ENGINE_LIB").ok().filter(|path| std::path::Path::new(path).is_file())
    }

    fn score(source: &str) -> i64 {
        let target: Vec<&str> = TARGET.lines().collect();
        let lines: Vec<&str> = source.lines().collect();
        (0..target.len().max(lines.len())).filter(|i| target.get(*i) != lines.get(*i)).count() as i64
    }

    #[test]
    fn arguments_are_written_in_the_libraries_wire_format() {
        assert_eq!(encode(&json!("a,b\n(c)=[d]{e}\t\\")), "u:a\\Cb\\N\\Pc\\Q\\E\\Ld\\R\\Be\\D\\T\\\\");
        assert_eq!(encode(&json!([1, true, null, ["x"]])), "[1,1,none,[u:x]]");
        assert_eq!(pairs(&json!([{"t": ["fam", "int f;"]}, "junk"])), vec![("fam".to_string(), "int f;".to_string())]);
        assert!(pairs(&Value::Null).is_empty());
    }

    #[test]
    fn the_relocated_call_base_repair_answers_as_the_python_one_did() {
        // the first case of the library's recorded corpus (tests/golden/modules/direct_relocated_call_base.tsv), made through the ABI
        // the seed phase uses (`Expand` in deep_permute)
        let Some(library) = library() else { return };
        let source = "void copy(s32 destination, s32 length) {\n    char *base = gBase;\n    s32 i;\n    i = length * 12;\n    \n    transfer(x, (s32)(base + i), z);\n}\n";
        let rows = json!([["r", "lui $a1, %hi(gBase)", "lui $t0, %hi(gBase)"], ["r", "addiu $a1, $a1, %lo(gBase)", "addiu $t0, $t0, %lo(gBase)"],
                          [" ", "sll $a2, $s0, 2", "sll $a2, $s0, 2"], [" ", "jal transfer", "jal transfer"],
                          ["r", "addu $a1, $v1, $a1", "addu $a1, $t0, $v1"]]);
        let answer = dispatch(&library, "direct_relocated_call_base.variants", &[json!(source), json!("copy"), json!("extern char gBase[];"), rows]).unwrap();
        assert_eq!(pairs(&answer), vec![("direct_relocated_call_base".to_string(), source.replace("(base + i)", "(i + gBase)"))]);
    }

    #[test]
    fn the_diff_gated_router_answers_through_the_abi_where_it_covers_the_toolchain() {
        // the saved-draft and draft-restart passes' router (decomp-repair 0.6.740's diff_gated_repairs), as `Expand` calls it; a
        // library from before it answers null, and the app then keeps those passes in Python
        let Some(library) = library() else { return };
        if dispatch(&library, "diff_gated_repairs.covers", &[json!("mips"), json!("ido-7.1")]).unwrap() != json!(true) {
            return;
        }
        let source = "int f(int a) {\n    int b;\n    int c;\n    b = a + 1;\n    c = g(b);\n    return c;\n}\n";
        let rows = json!([[" ", "addiu $sp, $sp, -32", "addiu $sp, $sp, -32"], ["i", "addiu $sp, $sp, -40", "addiu $sp, $sp, -32"]]);
        let call = |toolchain: &str| dispatch(&library, "diff_gated_repairs.proposals",
                                              &[json!(source), json!("f"), json!(""), json!("mips"), json!(toolchain), rows.clone(), json!(""), json!([])]).unwrap();
        let grown = pairs(&call("ido-7.1"));
        assert!(!grown.is_empty() && grown.iter().all(|(_, child)| child != source), "{grown:?}");
        assert_eq!(call("gcc-2.7.2-kmc"), Value::Null, "the KMC path is not in the library yet: handed back");
    }

    #[test]
    fn a_missing_or_wrong_library_is_a_sentence_not_a_crash() {
        let options = EngineOptions { max_candidates: 50, ..Default::default() };
        let Err(message) = RustEngine::open("/nonexistent/libdecomprepair_core.dylib", &config(), &options) else { panic!("opened a missing file") };
        assert!(message.contains("cannot load the engine library"), "{message}");
        let this_binary = std::env::current_exe().unwrap();
        let Err(message) = RustEngine::open(this_binary.to_str().unwrap(), &config(), &options) else { panic!("opened an executable") };
        assert!(message.contains("cannot load") || message.contains("has no decomprepair_search"), "{message}");
    }

    #[test]
    fn the_real_engine_hands_out_candidates_and_every_report_is_known() {
        let Some(path) = library() else { return };
        let options = EngineOptions { max_candidates: 400, ..Default::default() };
        let mut engine = RustEngine::open(&path, &config(), &options).expect("the library opens");
        let mut handed: Vec<Candidate> = vec![];
        let mut rounds = 0;
        while !engine.done() && handed.len() < 200 && rounds < 400 {
            rounds += 1;
            let batch = engine.next_batch(8);
            for candidate in &batch {
                // every candidate is reported, even the ones this toy judge would call a failure
                let value = score(&candidate.source);
                engine.report(candidate.id, if value > 6 { None } else { Some(value) }, value == 0);
            }
            handed.extend(batch);
        }
        assert!(!handed.is_empty(), "the engine proposed nothing for a function with two statements to swap");
        let ids: std::collections::HashSet<u64> = handed.iter().map(|c| c.id).collect();
        assert_eq!(ids.len(), handed.len(), "no candidate is handed out twice");
        assert_eq!(engine.unknown, 0, "every report named a candidate the engine had handed out");
        assert_eq!(engine.stats().proposed, engine.stats().reported);
        assert!(engine.best().is_some());
    }

    #[test]
    fn the_real_engine_takes_output_tokens_and_learns_from_them_when_asked() {
        let Some(path) = library() else { return };
        // the toy judge: candidates that score alike compiled alike, so the token a judge would send is the score
        let run = |feedback: bool| {
            let options = EngineOptions { max_candidates: 400, context: Some(json!({ "feedback": feedback })), ..Default::default() };
            let mut engine = RustEngine::open(&path, &config(), &options).expect("the library opens");
            let (mut rounds, mut reported) = (0, 0);
            while !engine.done() && rounds < 400 {
                rounds += 1;
                for candidate in engine.next_batch(4) {
                    let value = score(&candidate.source);
                    engine.report_output(candidate.id, Some(value), value == 0, None, Some(format!("s{value}")));
                    reported += 1;
                }
            }
            assert_eq!(engine.unknown, 0, "every report named a candidate the engine had handed out");
            (engine.best().map(|b| b.1), reported)
        };
        let (off, off_reported) = run(false);
        let (on, on_reported) = run(true);
        assert!(off_reported > 1 && on_reported > 1, "the engine proposed candidates to report on");
        assert!(on <= off, "learning from outputs finds at least what the search finds without: {on:?} against {off:?}");
    }

    /// `deep_permute::run` over a throwaway project database with the no-compiler judge (a score is the lines that differ from TARGET).
    fn process(extra: &[&str]) -> (i32, Vec<Value>) {
        use std::io::Write;
        use std::sync::atomic::AtomicBool;
        use std::sync::{Arc, Mutex};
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
        static COUNTER: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let folder = std::env::temp_dir().join(format!("deep-engine-{}-{}", std::process::id(), COUNTER.fetch_add(1, std::sync::atomic::Ordering::Relaxed)));
        std::fs::create_dir_all(&folder).unwrap();
        let db = folder.join("project.sqlite3");
        let conn = rusqlite::Connection::open(&db).unwrap();
        conn.execute_batch("CREATE TABLE functions(id INTEGER PRIMARY KEY, name TEXT, status TEXT, best_score INTEGER, best_source TEXT);").unwrap();
        conn.execute("INSERT INTO functions VALUES(7,'f','open',40,?1)", [BASE]).unwrap();
        drop(conn);
        std::fs::write(folder.join("target.c"), TARGET).unwrap();
        let bytes = Arc::new(Mutex::new(vec![]));
        let out: crate::deep_permute::Out = Arc::new(Mutex::new(Box::new(Sink(Arc::clone(&bytes)))));
        let mut args: Vec<String> = ["--project-db", db.to_str().unwrap(), "--function", "f", "--minutes", "1", "--max-variants", "150", "--profile", "1",
                                     "--workers", "2", "--judge-target", folder.join("target.c").to_str().unwrap()]
            .iter().map(|text| text.to_string()).collect();
        args.extend(extra.iter().map(|text| text.to_string()));
        let code = crate::deep_permute::run(&args, &out, &Arc::new(AtomicBool::new(false)));
        let text = String::from_utf8(bytes.lock().unwrap().clone()).unwrap();
        let _ = std::fs::remove_dir_all(&folder);
        (code, text.lines().map(|line| serde_json::from_str(line).unwrap()).collect())
    }

    #[test]
    fn a_library_that_does_not_load_leaves_the_stand_in_and_says_why() {
        let (code, events) = process(&["--engine-lib", "/nonexistent/libdecomprepair_core.dylib"]);
        assert_eq!(code, 0);
        assert_eq!(events[0]["engine"], "swap-stub");
        assert!(events[0]["engine_fallback"].as_str().unwrap().contains("cannot load the engine library"));
        assert_eq!(events.last().unwrap()["type"], "done");
        let (_, events) = process(&[]);
        assert_eq!((events[0]["engine"].as_str(), events[0]["engine_fallback"].is_null()), (Some("swap-stub"), true));
    }

    #[test]
    fn the_search_loop_over_the_real_engine_reports_everything_it_hands_out() {
        let Some(path) = library() else { return };
        let (code, events) = process(&["--engine-lib", &path, "--engine-config", r#"{"arch":"mips"}"#, "--shard", "0/1"]);
        assert_eq!(code, 0);
        assert_eq!(events[0]["engine"], "rust-search");
        assert!(events[0]["engine_fallback"].is_null());
        let done = events.last().unwrap();
        assert_eq!(done["type"], "done");
        assert!(["match", "exhausted", "budget"].contains(&done["reason"].as_str().unwrap()), "{done}");
        if done["reason"] != "match" {
            assert_eq!(done["proposed"], done["tried"], "a search that ended with nothing in flight judged every candidate it was handed");
        }
        assert!(done["handoff"].is_array());
        let (code, events) = process(&["--engine-lib", &path, "--shard", "3/2"]);
        assert_eq!((code, events.last().unwrap()["reason"].as_str()), (1, Some("error")));
        // the "every known repair" pass: the library's own profile, which hands nothing (no random rewriting) back
        let (code, events) = process(&["--engine-lib", &path, "--search-profile", "all_repairs"]);
        assert_eq!(code, 0);
        assert_eq!(events[0]["engine"], "rust-search");
        let done = events.last().unwrap();
        if done["reason"] != "match" {
            assert_eq!(done["handoff"], json!([]), "{done}");
        }
    }

    #[test]
    fn the_real_engine_is_deterministic_for_the_same_reports() {
        let Some(path) = library() else { return };
        let run = || {
            let mut engine = RustEngine::open(&path, &config(), &EngineOptions { max_candidates: 60, ..Default::default() }).unwrap();
            let mut ids = vec![];
            for _ in 0..30 {
                let batch = engine.next_batch(4);
                if batch.is_empty() && engine.done() {
                    break;
                }
                for candidate in batch {
                    ids.push(candidate.id);
                    engine.report(candidate.id, Some(score(&candidate.source)), false);
                }
            }
            ids
        };
        assert_eq!(run(), run());
    }
}
