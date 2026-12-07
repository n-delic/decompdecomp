//! `{"cmd":"generate"}` of `deep-lanes`: the proposal calls the Python proposal worker (app/deep_proposal_worker.py) would make,
//! answered by decomp-repair's Rust core in this process instead.
//!
//! The app (app/rust_generate.py) decides which calls of a proposal request are the library's Rust and sends only those, already
//! resolved to what the worker would have run, so the answer is the worker's answer:
//! * `{"kind":"dispatch","name":"module.variants","args":[..]}`: a hand-wired module routed to its checked Rust twin
//!   (app/rust_twins.py), its arguments bound in the signature's order with the defaults filled in, as the twin's wrapper sends them;
//! * `{"kind":"run","module":m,"context":{..}}`: `decomprepair.registry.run(m, **context)` of a declared repair, the request the
//!   draft pass's `repair_batch` already sends the library for the same repairs.
//!
//! Every call is answered on its own (`results`, in request order): `{"value": [...]}` shaped as the worker's `generation_calls.serve`
//! shapes it (each top-level tuple a list), or `{"unsupported": why}` when the library has no answer (`ni`, a panic, an error, a
//! result that is not a list) so the caller asks the Python worker for that call alone. A request this cannot read, or a missing
//! library, answers `{"unsupported": why}` as a whole.
//!
//! Like `deep_engine`, the library is loaded at run time (the gateway builds offline, with no dependency on it): the request's `lib`
//! or `DECOMP_REPAIR_ENGINE_LIB`, the file app/native_library.py installs next to the `decomprepair` package.
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::Instant;

type DispatchFn = unsafe extern "C" fn(*const u8, usize, *const u8, usize, *mut usize) -> *mut u8;
type RunManyFn = unsafe extern "C" fn(*const u8, usize, usize, *mut usize) -> *mut u8;
type FreeFn = unsafe extern "C" fn(*mut u8, usize);

#[derive(Clone, Copy)]
struct Library {
    dispatch: DispatchFn,
    run_many: Option<RunManyFn>,
    free: FreeFn,
}

/// The stack of a thread that runs a call: a deeply nested source must not overflow it (the library's own workers use 256 MB,
/// reserved and committed as used).
const STACK: usize = 256 << 20;
/// Calls of one request answered at once: the lane process shares the machine with the compilers.
const THREADS: usize = 4;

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

#[cfg(unix)]
fn open(path: &str) -> Result<Library, String> {
    use std::ffi::{CStr, CString};
    let c_path = CString::new(path).map_err(|_| "the repair library path has a NUL byte".to_string())?;
    // SAFETY: NUL-terminated strings; the library is never closed, so the symbols stay valid for the process.
    unsafe {
        let handle = dl::dlopen(c_path.as_ptr(), dl::RTLD_NOW);
        if handle.is_null() {
            let why = dl::dlerror();
            let why = if why.is_null() { String::new() } else { CStr::from_ptr(why).to_string_lossy().into_owned() };
            return Err(format!("cannot load the repair library {path}: {why}"));
        }
        let symbol = |name: &str| {
            let c_name = CString::new(name).unwrap();
            let found = dl::dlsym(handle, c_name.as_ptr());
            if found.is_null() { None } else { Some(found) }
        };
        let need = |name: &str| symbol(name).ok_or_else(|| format!("{path} has no {name}"));
        Ok(Library {
            dispatch: std::mem::transmute::<*mut std::ffi::c_void, DispatchFn>(need("decomprepair_dispatch")?),
            run_many: symbol("decomprepair_run_many_json").map(|found| std::mem::transmute::<*mut std::ffi::c_void, RunManyFn>(found)),
            free: std::mem::transmute::<*mut std::ffi::c_void, FreeFn>(need("decomprepair_free")?),
        })
    }
}

#[cfg(not(unix))]
fn open(path: &str) -> Result<Library, String> {
    Err(format!("loading the repair library {path} is not supported on this platform yet"))
}

/// The library at `path`, loaded once per process.
fn library(path: &str) -> Result<Library, String> {
    static LOADED: OnceLock<Mutex<HashMap<String, Result<Library, String>>>> = OnceLock::new();
    let mut loaded = LOADED.get_or_init(Default::default).lock().unwrap();
    loaded.entry(path.to_string()).or_insert_with(|| open(path)).clone()
}

fn owned(library: &Library, pointer: *mut u8, length: usize) -> Option<Vec<u8>> {
    if pointer.is_null() {
        return None;
    }
    // SAFETY: the library returned `length` valid bytes at `pointer`; they are freed with its own `decomprepair_free`.
    let bytes = unsafe { std::slice::from_raw_parts(pointer, length) }.to_vec();
    unsafe { (library.free)(pointer, length) };
    Some(bytes)
}

/// An escaped wire text (`u:`), unescaped as decomprepair._rust_core does: a `\\` before a letter it does not know stays.
fn unescape(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len());
    let mut chars = raw.chars();
    while let Some(c) = chars.next() {
        if c != '\\' {
            out.push(c);
            continue;
        }
        match chars.next() {
            Some(next) => match next {
                '\\' => out.push('\\'),
                'T' => out.push('\t'),
                'N' => out.push('\n'),
                'C' => out.push(','),
                'L' => out.push('['),
                'R' => out.push(']'),
                'P' => out.push('('),
                'Q' => out.push(')'),
                'E' => out.push('='),
                'B' => out.push('{'),
                'D' => out.push('}'),
                other => {
                    out.push('\\');
                    out.push(other);
                }
            },
            None => out.push('\\'),
        }
    }
    out
}

/// The items of a list's inside, split at its top-level commas (`_split_items`).
fn items(inner: &str) -> Vec<&str> {
    if inner.is_empty() {
        return Vec::new();
    }
    let (mut out, mut depth, mut start) = (Vec::new(), 0i64, 0usize);
    for (at, c) in inner.char_indices() {
        match c {
            '[' | '(' => depth += 1,
            ']' | ')' => depth -= 1,
            ',' if depth == 0 => {
                out.push(&inner[start..at]);
                start = at + 1;
            }
            _ => {}
        }
    }
    out.push(&inner[start..]);
    out
}

/// A raw wire answer as the worker decodes it (`decomprepair._rust_core._dec`), tuples as lists; None for what it would reject.
pub fn decode(raw: &str, top: bool) -> Option<Value> {
    if raw == "none" {
        return Some(Value::Null);
    }
    if let Some(text) = raw.strip_prefix("u:") {
        return Some(Value::String(unescape(text)));
    }
    if let Some(hex) = raw.strip_prefix("s:") {
        if hex == "-" {
            return Some(Value::String(String::new()));
        }
        return hex.split('.').map(|h| u32::from_str_radix(h, 16).ok().and_then(char::from_u32)).collect::<Option<String>>().map(Value::String);
    }
    if let Some(flag) = raw.strip_prefix("b:") {
        return Some(Value::Bool(flag == "1"));
    }
    if let Some(number) = raw.strip_prefix("i:") {
        return number.trim().parse::<i64>().ok().map(Value::from);
    }
    if (raw.starts_with('[') && raw.ends_with(']') || raw.starts_with('(') && raw.ends_with(')')) && raw.len() >= 2 {
        return items(&raw[1..raw.len() - 1]).into_iter().map(|item| decode(item, false)).collect::<Option<Vec<_>>>().map(Value::Array);
    }
    if !top {
        return raw.trim().parse::<i64>().ok().map(Value::from);
    }
    None
}

fn dispatch(library: &Library, name: &str, args: &[Value]) -> Value {
    let wire = args.iter().map(crate::deep_engine::encode).collect::<Vec<_>>().join("\t");
    let mut length = 0usize;
    // SAFETY: both buffers are valid for their lengths.
    let pointer = unsafe { (library.dispatch)(name.as_ptr(), name.len(), wire.as_ptr(), wire.len(), &mut length) };
    let Some(bytes) = owned(library, pointer, length) else {
        return json!({"unsupported": format!("the library has no answer for {name}")});
    };
    let Ok(raw) = String::from_utf8(bytes) else {
        return json!({"unsupported": format!("the library's answer to {name} is not UTF-8")});
    };
    if raw == "ni" {
        return json!({"unsupported": format!("the library hands {name} back")});
    }
    match decode(&raw, true) {
        Some(Value::Array(items)) => json!({"value": Value::Array(items)}),
        Some(_) => json!({"unsupported": format!("{name} answered something that is not a list")}),
        None => json!({"unsupported": format!("the library's answer to {name} is not in the wire format")}),
    }
}

/// The declared repairs' answers in one `decomprepair_run_many_json` call, in order (`registry.run`'s `[(family, source)]`).
fn run_many(library: &Library, calls: &[(usize, &Value)]) -> Vec<Value> {
    let Some(run) = library.run_many else {
        return calls.iter().map(|_| json!({"unsupported": "the library has no decomprepair_run_many_json"})).collect();
    };
    let requests: Vec<Value> = calls.iter().map(|(_, call)| json!({"module": call["module"], "context": call["context"]})).collect();
    let body = Value::Array(requests).to_string();
    let mut length = 0usize;
    // SAFETY: the body is valid for its length.
    let pointer = unsafe { run(body.as_ptr(), body.len(), THREADS, &mut length) };
    let answers = owned(library, pointer, length).and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok());
    let answers = answers.as_ref().and_then(Value::as_array).filter(|items| items.len() == calls.len());
    let Some(answers) = answers else {
        return calls.iter().map(|_| json!({"unsupported": "the library did not answer the declared repairs"})).collect();
    };
    answers.iter().zip(calls).map(|(answer, (_, call))| {
        if let Some(error) = answer.get("error") {
            return json!({"unsupported": format!("{}: {} ({})", call["module"].as_str().unwrap_or("?"), error.as_str().unwrap_or("error"),
                                                 answer["kind"].as_str().unwrap_or(""))});
        }
        let Some(children) = answer["children"].as_array() else {
            return json!({"unsupported": "the library's answer has no children"});
        };
        let pairs: Option<Vec<Value>> = children.iter().map(|child| Some(json!([child["family"].as_str()?, child["source"].as_str()?]))).collect();
        match pairs {
            Some(pairs) => json!({"value": pairs}),
            None => json!({"unsupported": "a child without a family or source"}),
        }
    }).collect()
}

/// The answer to one `generate` request (without its `type` and `ident`).
pub fn answer(request: &Value) -> Value {
    let started = Instant::now();
    let Some(calls) = request["calls"].as_array() else {
        return json!({"unsupported": "the request has no calls"});
    };
    let path = request["lib"].as_str().map(str::to_string).filter(|text| !text.is_empty())
        .or_else(|| std::env::var("DECOMP_REPAIR_ENGINE_LIB").ok().filter(|text| !text.is_empty()));
    let Some(path) = path else {
        return json!({"unsupported": "no repair library (DECOMP_REPAIR_ENGINE_LIB)"});
    };
    let library = match library(&path) {
        Ok(library) => library,
        Err(error) => return json!({"unsupported": error}),
    };
    let mut results: Vec<Value> = vec![Value::Null; calls.len()];
    let mut runs = Vec::new();
    let mut dispatches = Vec::new();
    for (index, call) in calls.iter().enumerate() {
        match call["kind"].as_str() {
            Some("run") if call["module"].is_string() && call["context"].is_object() => runs.push((index, call)),
            Some("dispatch") if call["name"].is_string() && call["args"].is_array() => dispatches.push((index, call)),
            _ => results[index] = json!({"unsupported": "not a call this process runs"}),
        }
    }
    if !runs.is_empty() {
        for ((index, _), result) in runs.iter().zip(run_many(&library, &runs)) {
            results[*index] = result;
        }
    }
    if !dispatches.is_empty() {
        let next = AtomicUsize::new(0);
        let done: Mutex<Vec<(usize, Value)>> = Mutex::new(Vec::new());
        std::thread::scope(|scope| {
            let workers = THREADS.min(dispatches.len());
            let mut spawned = 0;
            for _ in 0..workers {
                let (next, done, dispatches, library) = (&next, &done, &dispatches, &library);
                let worker = std::thread::Builder::new().name("deep-generate".into()).stack_size(STACK).spawn_scoped(scope, move || loop {
                    let at = next.fetch_add(1, Ordering::Relaxed);
                    let Some((index, call)) = dispatches.get(at) else { break };
                    let args = call["args"].as_array().cloned().unwrap_or_default();
                    let value = dispatch(library, call["name"].as_str().unwrap_or(""), &args);
                    done.lock().unwrap().push((*index, value));
                });
                spawned += worker.is_ok() as usize;
            }
            if spawned == 0 {
                for (index, call) in &dispatches {
                    let args = call["args"].as_array().cloned().unwrap_or_default();
                    done.lock().unwrap().push((*index, dispatch(&library, call["name"].as_str().unwrap_or(""), &args)));
                }
            }
        });
        for (index, value) in done.into_inner().unwrap() {
            results[index] = value;
        }
    }
    for result in results.iter_mut().filter(|result| result.is_null()) {
        *result = json!({"unsupported": "no thread answered the call"});
    }
    json!({"results": results, "ms": started.elapsed().as_secs_f64() * 1000.0})
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_wire_decodes_as_the_worker_decodes_it() {
        let raw = "[(u:abs_idiom,u:int f(int a) \\B return a\\C 1; \\D\\N),(u:x\\Zy,s:41.42)]";
        assert_eq!(decode(raw, true), Some(json!([["abs_idiom", "int f(int a) { return a, 1; }\n"], ["x\\Zy", "AB"]])));
        assert_eq!(decode("[i:3,b:1,none,[]]", true), Some(json!([3, true, null, []])));
        assert_eq!(decode("garbage", true), None);
    }

    #[test]
    fn a_request_without_a_library_or_calls_is_unsupported() {
        assert!(answer(&json!({})).get("unsupported").is_some());
        let missing = answer(&json!({"calls": [], "lib": "/nonexistent/libdecomprepair_core.so"}));
        assert!(missing["unsupported"].as_str().unwrap().contains("cannot load"), "{missing}");
    }
}
