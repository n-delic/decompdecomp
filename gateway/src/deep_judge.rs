//! The native judge of `deep-permute --judge rust`: compile a candidate, link it at the function's real address, compare it with
//! the target and score it, all inside the gateway process, so judging runs on every core instead of behind Python's interpreter lock.
//!
//! What is native, per candidate: the source check the app's compiler front end makes (`compiler.check_source`), the compile with
//! the project's own command, the ROM link (`mips_rom::link_bytes`, the code `desktop-judge` runs for the app) and the score
//! (`mips_diff::PreparedComparison::summary`, the numbers `RustJudge._summary` reads). Python prepares one *plan* per function
//! (`app/deep_judge_plan.py`: the compile command with its staged headers, the target, the comparison and the project's ROM inputs),
//! so what runs here is exactly the command and the inputs the app's own judge would use.
//!
//! What stays Python's, always, for anything that could be kept: a candidate that matches or beats the best is judged again by
//! the app's judge (`--judge-argv`, `deep_judge_worker.py` -> `Search._score`), which writes the attempt, the best source, the
//! diff rows and the match, and whose verdict is the one the search sees. The native score only ever ranks candidates that are not
//! kept, so it can never make a function match. A candidate the native path cannot judge the way Python does (a name the
//! function was renamed from, C++ names in the object, a link the project reader declines) is handed to the same Python judge.
//!
//! Not written by this path (the app's judge writes them for the candidates it judges): the miss cache, the recipes and the kept
//! diffs of ordinary misses. They feed later passes' ranking and are lost for natively judged misses; see docs/RUST_MIGRATION_PLAN.md.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicI64, AtomicU64, Ordering};
use std::sync::{Arc, LazyLock};
use std::time::{Duration, Instant};

use regex::Regex;
use serde_json::{json, Value};

use crate::deep_permute::{Judge, Verdict};
use crate::{mips_diff, mips_elf, mips_rom, rom_project};

const MAX_SOURCE_BYTES: usize = 256 * 1024;
const NO_BEST: i64 = i64::MAX;

// ---- the source check (compiler.check_source) ------------------------------------------------------------------------------

static COMMENTS_AND_STRINGS: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#"(?s)//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'"#).unwrap());
static INCLUDE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r#"#\s*include\s*"([^"]+)""#).unwrap());
static FORBIDDEN: LazyLock<Vec<(Regex, &'static str)>> = LazyLock::new(|| {
    [
        (r"\b(__)?asm(__)?\b", "inline assembly is not allowed: matches must come from C"),
        (r"\b(GLOBAL_ASM|INCLUDE_ASM|INCLUDE_RODATA|NON_MATCHING)\b", "asm-include macros are not allowed"),
        (r"\.incbin\b", ".incbin is not allowed"),
        (r"__attribute__\s*\(\(\s*(section|naked)\b", "section/naked attributes are not allowed"),
        (r"(#\s*pragma|\b_Pragma)\b", "pragmas are not allowed (ask the project admin to whitelist one)"),
        (r"#\s*include\s*<", "system includes are not allowed; everything you need is in context.h"),
    ]
    .into_iter()
    .map(|(pattern, why)| (Regex::new(pattern).unwrap(), why))
    .collect()
});
// A C object's symbols that `elfobj.unmangle` could rewrite (C++ and GCC 2.9x names): the native path leaves those to Python.
static MANGLED: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[A-Za-z_]\w*?__(?:[FQCtH]|\d)").unwrap());

/// `compiler.check_source`: C that could match without being C, or reach outside the sandbox, is refused (the candidate fails).
pub fn check_source(source: &str, max_bytes: usize) -> Result<(), &'static str> {
    if source.len() > max_bytes {
        return Err("source too large");
    }
    for found in INCLUDE.captures_iter(source) {
        let path = &found[1];
        if path.starts_with('/') || path.split('/').any(|part| part == "..") {
            return Err("include path not allowed");
        }
    }
    let code = COMMENTS_AND_STRINGS.replace_all(source, " ");
    for (pattern, why) in FORBIDDEN.iter() {
        if pattern.is_match(&code) {
            return Err(why);
        }
    }
    Ok(())
}

/// Whether the object holds a name `elfobj.unmangle` might change, or cannot be read here: Python judges it.
pub fn needs_unmangle(object: &[u8]) -> bool {
    let Some(elf) = mips_elf::Elf::read(object) else { return true };
    let Some(symtab) = elf.section(".symtab") else { return true };
    let Some(symbols) = elf.symbols(symtab) else { return true };
    symbols
        .iter()
        .any(|symbol| symbol.name.contains('$') || symbol.name.starts_with("_Z") || symbol.name.starts_with("__0") || MANGLED.is_match(symbol.name))
}

// ---- the plan ----------------------------------------------------------------------------------------------------------------

/// What Python prepared for one function (see `app/deep_judge_plan.py`).
#[derive(Debug)]
pub struct Plan {
    /// A folder this process owns for the run: the staged `include/` (with `context.h`) and one folder per compile.
    pub stage: PathBuf,
    pub include: String,
    /// The compile command with `{src}`, `{obj}` and `{include}` still in it, and the launcher words that come before it.
    pub argv: Vec<String>,
    pub wrap: Vec<String>,
    /// Text before `#include "context.h"` (the toolchain's prelude and intrinsics).
    pub prelude: String,
    pub source_name: String,
    pub timeout: Duration,
    /// Names the function was called before: a candidate that mentions one is renamed by Python (`canonical_source`).
    pub aliases: Vec<String>,
    pub target: Value,
    pub comparison: Value,
    pub align_branches: bool,
    pub rom_offset: i64,
    pub project_inputs: Value,
    pub max_bytes: usize,
}

impl Plan {
    pub fn load(path: &Path) -> Result<Plan, String> {
        let text = std::fs::read_to_string(path).map_err(|error| format!("cannot read --judge-plan {}: {error}", path.display()))?;
        let value: Value = serde_json::from_str(&text).map_err(|error| format!("--judge-plan is not JSON: {error}"))?;
        Plan::from_value(&value)
    }

    pub fn from_value(value: &Value) -> Result<Plan, String> {
        if value["version"].as_u64() != Some(1) {
            return Err("unsupported judge plan version".into());
        }
        let text = |key: &str| value[key].as_str().map(str::to_string).ok_or_else(|| format!("the judge plan has no `{key}`"));
        let words = |key: &str| -> Result<Vec<String>, String> {
            value[key]
                .as_array()
                .ok_or_else(|| format!("the judge plan has no `{key}`"))?
                .iter()
                .map(|word| word.as_str().map(str::to_string).ok_or_else(|| format!("`{key}` holds a non-string")))
                .collect()
        };
        Ok(Plan {
            stage: PathBuf::from(text("stage")?),
            include: text("include")?,
            argv: words("argv")?,
            wrap: words("wrap")?,
            prelude: text("prelude")?,
            source_name: text("source_name")?,
            timeout: Duration::from_millis(value["timeout_ms"].as_u64().unwrap_or(15_000).max(1)),
            aliases: words("aliases")?,
            target: value["target"].clone(),
            comparison: value["comparison"].clone(),
            align_branches: value["align_branches"].as_bool().unwrap_or(false),
            rom_offset: value["rom_offset"].as_i64().ok_or("the judge plan has no `rom_offset`")?,
            project_inputs: value["project_inputs"].clone(),
            max_bytes: value["max_bytes"].as_u64().map(|n| n as usize).unwrap_or(MAX_SOURCE_BYTES),
        })
    }

    /// The compile command for one job folder, `{src}`/`{obj}`/`{include}` filled in as `compiler._compile_as` does.
    pub fn command(&self, job: &Path) -> Vec<String> {
        let root = job.to_string_lossy();
        let source = format!("{root}/{}", self.source_name);
        let object = format!("{root}/func.o");
        let mut argv: Vec<String> = self.wrap.clone();
        for word in &self.argv {
            let word = match word.as_str() {
                "{src}" => source.clone(),
                "{obj}" => object.clone(),
                "{include}" => self.include.clone(),
                other => other.to_string(),
            };
            argv.push(word.replace("{include}", &self.include));
        }
        argv
    }

    /// The file the compiler reads: the prelude, the staged header and the candidate's lines numbered from 1.
    pub fn file(&self, source: &str) -> String {
        format!("{}#include \"context.h\"\n#line 1 \"{}\"\n{source}\n", self.prelude, self.source_name)
    }
}

// ---- compiling ---------------------------------------------------------------------------------------------------------------

pub enum Compiled {
    Object(Vec<u8>),
    /// The compiler said no (or timed out, or the stop came): the candidate has no score, as in Python.
    Failed,
}

fn compile(plan: &Plan, source: &str, job: &Path, stopped: &AtomicBool) -> Result<Compiled, String> {
    std::fs::create_dir_all(job).map_err(|error| format!("cannot make {}: {error}", job.display()))?;
    std::fs::write(job.join(&plan.source_name), plan.file(source)).map_err(|error| format!("cannot write the candidate: {error}"))?;
    let argv = plan.command(job);
    let (program, rest) = argv.split_first().ok_or("the judge plan has an empty compile command")?;
    let log = std::fs::File::create(job.join("compile.log")).map_err(|error| error.to_string())?;
    let mut child = Command::new(program)
        .args(rest)
        .current_dir(job)
        .stdin(Stdio::null())
        .stdout(log.try_clone().map_err(|error| error.to_string())?)
        .stderr(log)
        .spawn()
        .map_err(|error| format!("cannot start the compiler {program}: {error}"))?;
    let started = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) => {}
            Err(error) => return Err(format!("waiting for the compiler failed: {error}")),
        }
        if started.elapsed() >= plan.timeout || stopped.load(Ordering::Relaxed) {
            let _ = child.kill();
            let _ = child.wait();
            return Ok(Compiled::Failed);
        }
        std::thread::sleep(Duration::from_millis(2));
    };
    let object = job.join("func.o");
    if !status.success() || !object.exists() {
        return Ok(Compiled::Failed);
    }
    std::fs::read(&object).map(Compiled::Object).map_err(|error| format!("cannot read the object: {error}"))
}

// ---- the judge ---------------------------------------------------------------------------------------------------------------

/// What the native link-and-score step says about an object: Err means "decline, Python judges this one".
pub type Linker = Box<dyn Fn(&[u8]) -> Result<Linked, String> + Send + Sync>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Linked {
    pub exact: bool,
    pub score: i64,
}

/// The native path's own answer for one candidate.
#[derive(Debug, PartialEq, Eq)]
pub enum Native {
    /// The source check refused it (the app's compile refuses it too).
    Rejected,
    /// It did not compile (or timed out, or the search was stopped).
    Failed,
    /// The native path cannot judge it as Python does: the app's judge must.
    Declined(String),
    Scored(Linked),
}

#[derive(Default)]
pub struct Counters {
    pub native: AtomicU64,
    pub delegated: AtomicU64,
    pub authoritative: AtomicU64,
    pub mismatches: AtomicU64,
    pub rejected: AtomicU64,
    pub failed: AtomicU64,
}

pub struct Shared {
    plan: Plan,
    link: Linker,
    /// The app's own judge: judges every candidate that could be kept, and everything the native path declines.
    recorder: Arc<dyn Judge>,
    best: AtomicI64,
    stopped: AtomicBool,
    reported: AtomicBool,
    jobs: AtomicU64,
    pub counters: Counters,
}

impl Shared {
    pub fn new(plan: Plan, link: Linker, recorder: Arc<dyn Judge>, best: Option<i64>) -> Arc<Shared> {
        Arc::new(Shared { plan, link, recorder, best: AtomicI64::new(best.unwrap_or(NO_BEST)), stopped: AtomicBool::new(false), reported: AtomicBool::new(false), jobs: AtomicU64::new(0), counters: Counters::default() })
    }

    /// The real link-and-score: `mips_rom::link_bytes` against the project's ROM, then the prepared comparison's summary.
    pub fn rom_linker(plan: &Plan) -> Result<Linker, String> {
        let project = rom_project::Project::load(plan.project_inputs.clone())?;
        let comparison = mips_diff::PreparedComparison::from_value(&plan.comparison)?.ok_or("the target cannot be compared natively")?;
        let (target, offset, align) = (plan.target.clone(), plan.rom_offset, plan.align_branches);
        Ok(Box::new(move |object: &[u8]| {
            // One small single-threaded runtime per call site thread: the link is async only because its reader may be remote.
            thread_local! {
                static RUNTIME: tokio::runtime::Runtime = tokio::runtime::Builder::new_current_thread().build().expect("a tokio runtime");
            }
            let mut reader = ProjectReader(project.view(Some(offset))?);
            let linked = RUNTIME.with(|runtime| runtime.block_on(mips_rom::link_bytes(object, &target, &mut reader)))?;
            if !linked["code"].is_string() {
                return Err("the link produced no code".into());
            }
            let summary = comparison.summary(&linked["code"], &linked["relocs"], align)?;
            let score = summary["score"].as_i64().ok_or("the comparison produced no score")?;
            let exact = linked["exact"].as_bool().ok_or("the link has no verdict")?;
            Ok(Linked { exact, score })
        }))
    }

    pub fn best(&self) -> Option<i64> {
        Some(self.best.load(Ordering::Relaxed)).filter(|best| *best != NO_BEST)
    }

    fn authoritative(&self, source: &str, native: Option<Linked>) -> Verdict {
        self.counters.authoritative.fetch_add(1, Ordering::Relaxed);
        let verdict = self.recorder.judge(source);
        if let Some(score) = verdict.score {
            self.best.fetch_min(score, Ordering::Relaxed);
        }
        if let Some(native) = native {
            let said = if native.exact { 0 } else { native.score.max(1) };
            if verdict.score != Some(said) {
                self.counters.mismatches.fetch_add(1, Ordering::Relaxed);
                eprintln!("deep judge: native score {said} but the app's judge says {:?} (the app's is kept)", verdict.score);
            }
        }
        verdict
    }

    fn delegate(&self, source: &str, why: &str) -> Verdict {
        self.counters.delegated.fetch_add(1, Ordering::Relaxed);
        if std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some() {
            eprintln!("deep judge: delegated to the app's judge: {why}");
        }
        self.authoritative_without_count(source)
    }

    fn authoritative_without_count(&self, source: &str) -> Verdict {
        let verdict = self.recorder.judge(source);
        if let Some(score) = verdict.score {
            self.best.fetch_min(score, Ordering::Relaxed);
        }
        verdict
    }

    /// What the native path alone says about a candidate, with nothing sent to the app's judge.
    pub fn native_only(&self, source: &str) -> Native {
        if self.plan.aliases.iter().any(|alias| source.contains(alias.as_str())) {
            return Native::Declined("a name the function had before".into());
        }
        if check_source(source, self.plan.max_bytes).is_err() {
            return Native::Rejected;
        }
        let job = self.plan.stage.join("jobs").join(self.jobs.fetch_add(1, Ordering::Relaxed).to_string());
        let compiled = compile(&self.plan, source, &job, &self.stopped);
        let _ = std::fs::remove_dir_all(&job);
        let object = match compiled {
            Ok(Compiled::Object(object)) => object,
            Ok(Compiled::Failed) => return Native::Failed,
            Err(message) => return Native::Declined(message),
        };
        if needs_unmangle(&object) {
            return Native::Declined("names the app's unmangler may rewrite".into());
        }
        match (self.link)(&object) {
            Ok(linked) => Native::Scored(linked),
            Err(message) => Native::Declined(message),
        }
    }

    pub fn judge_one(&self, source: &str) -> Verdict {
        match self.native_only(source) {
            Native::Rejected => {
                self.counters.rejected.fetch_add(1, Ordering::Relaxed);
                Verdict::default()
            }
            Native::Failed => {
                self.counters.failed.fetch_add(1, Ordering::Relaxed);
                Verdict::default()
            }
            Native::Declined(why) => self.delegate(source, &why),
            Native::Scored(linked) => {
                self.counters.native.fetch_add(1, Ordering::Relaxed);
                let score = if linked.exact { 0 } else { linked.score.max(1) };
                if linked.exact || score < self.best.load(Ordering::Relaxed) {
                    return self.authoritative(source, Some(linked));
                }
                Verdict { score: Some(score), matched: false, fatal: None }
            }
        }
    }

    pub fn summary(&self) -> String {
        let c = &self.counters;
        format!(
            "native {} judged here, {} rejected by the source check, {} did not compile, {} judged by the app (could be kept: {}, declined: {}), {} disagreements",
            c.native.load(Ordering::Relaxed),
            c.rejected.load(Ordering::Relaxed),
            c.failed.load(Ordering::Relaxed),
            c.authoritative.load(Ordering::Relaxed) + c.delegated.load(Ordering::Relaxed),
            c.authoritative.load(Ordering::Relaxed),
            c.delegated.load(Ordering::Relaxed),
            c.mismatches.load(Ordering::Relaxed),
        )
    }
}

/// One worker's handle on the shared judge.
pub struct NativeJudge(pub Arc<Shared>);

impl Judge for NativeJudge {
    fn judge(&self, source: &str) -> Verdict {
        self.0.judge_one(source)
    }

    fn stop(&self, grace: Duration) {
        self.0.stopped.store(true, Ordering::Relaxed);
        self.0.recorder.stop(grace);
        if !self.0.reported.swap(true, Ordering::Relaxed) {
            eprintln!("deep judge: {}", self.0.summary());
        }
    }
}

struct ProjectReader<'a>(rom_project::View<'a>);

impl mips_rom::Reader for ProjectReader<'_> {
    async fn ask(&mut self, request: Value) -> Result<Value, String> {
        self.0.lookup(&request)?.ok_or_else(|| "unsupported ROM lookup".to_string())
    }
}


/// `decomp-mcp-gateway deep-judge-score --judge-plan <file>`: a diagnostic. Reads `{"source": ...}` lines on stdin and prints what the
/// native path alone says (`{"result": "scored", "score", "exact"}`, `"rejected"`, `"failed"` or `{"result": "declined", "why"}`),
/// without any app judge behind it. The differential test (tests/test_deep_judge_plan.py) compares it with the app's own score.
pub fn score_serve(args: &[String]) -> i32 {
    use std::io::{BufRead, Write};
    let path = match args {
        [flag, path] if flag == "--judge-plan" => path,
        _ => {
            eprintln!("usage: decomp-mcp-gateway deep-judge-score --judge-plan <file>");
            return 2;
        }
    };
    let loaded = Plan::load(Path::new(path)).and_then(|plan| Shared::rom_linker(&plan).map(|link| (plan, link)));
    let (plan, link) = match loaded {
        Ok(pair) => pair,
        Err(message) => {
            eprintln!("{message}");
            return 1;
        }
    };
    struct None_;
    impl Judge for None_ {
        fn judge(&self, _source: &str) -> Verdict {
            Verdict::default()
        }
    }
    let shared = Shared::new(plan, link, Arc::new(None_), None);
    let stdin = std::io::stdin();
    let mut out = std::io::stdout().lock();
    for line in stdin.lock().lines() {
        let Ok(line) = line else { return 1 };
        let Ok(request) = serde_json::from_str::<Value>(&line) else { continue };
        let source = request["source"].as_str().unwrap_or("");
        let reply = match shared.native_only(source) {
            Native::Scored(linked) => json!({"result": "scored", "score": if linked.exact { 0 } else { linked.score.max(1) }, "exact": linked.exact}),
            Native::Rejected => json!({"result": "rejected"}),
            Native::Failed => json!({"result": "failed"}),
            Native::Declined(why) => json!({"result": "declined", "why": why}),
        };
        if writeln!(out, "{reply}").and_then(|_| out.flush()).is_err() {
            return 1;
        }
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    #[test]
    fn the_source_check_refuses_what_the_apps_compiler_front_end_refuses() {
        assert!(check_source("int f(void) { return 1; }", 1000).is_ok());
        for (source, why) in [
            ("int f(void) { __asm__(\"nop\"); }", "inline assembly"),
            ("int f(void) { asm(\"nop\"); }", "inline assembly"),
            ("INCLUDE_ASM(f);", "asm-include"),
            ("#pragma once\nint f;", "pragmas"),
            ("#include <stdio.h>\n", "system includes"),
            ("#include \"/etc/passwd\"\n", "include path"),
            ("#include \"../x.h\"\n", "include path"),
            ("__attribute__((section(\".text\"))) int f;", "section"),
            (".incbin \"x\"", ".incbin"),
        ] {
            let error = check_source(source, 1000).unwrap_err();
            assert!(error.contains(why.split_whitespace().next().unwrap()), "{source}: {error}");
        }
        // inside a comment or a string it is only text
        assert!(check_source("/* asm */ char *s = \"#pragma\"; // __asm__", 1000).is_ok());
        assert!(check_source("int f;", 3).is_err());
        assert!(check_source("#include \"context.h\"\n#include \"sub/dir.h\"", 1000).is_ok());
    }

    fn plan(stage: &Path, argv: &[&str]) -> Plan {
        Plan {
            stage: stage.to_path_buf(),
            include: format!("{}/include", stage.display()),
            argv: argv.iter().map(|s| s.to_string()).collect(),
            wrap: vec![],
            prelude: "/*p*/\n".into(),
            source_name: "func.c".into(),
            timeout: Duration::from_secs(5),
            aliases: vec!["old_name".into()],
            target: Value::Null,
            comparison: Value::Null,
            align_branches: false,
            rom_offset: 0,
            project_inputs: Value::Null,
            max_bytes: 1000,
        }
    }

    fn scratch(name: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!("deep-judge-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&path);
        std::fs::create_dir_all(&path).unwrap();
        path
    }

    #[test]
    fn the_command_and_the_compiled_file_are_the_apps() {
        let stage = scratch("command");
        let mut plan = plan(&stage, &["cc", "-I", "{include}", "-c", "{src}", "-o", "{obj}", "-I{include}/x"]);
        plan.wrap = vec!["prlimit".into(), "--".into()];
        let job = stage.join("jobs/0");
        let command = plan.command(&job);
        assert_eq!(command[..3], ["prlimit", "--", "cc"]);
        assert_eq!(command[command.len() - 1], format!("-I{}/include/x", stage.display()));
        assert!(command.contains(&format!("{}/func.c", job.display())) && command.contains(&format!("{}/func.o", job.display())));
        assert_eq!(plan.file("int f;"), "/*p*/\n#include \"context.h\"\n#line 1 \"func.c\"\nint f;\n");
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn a_plan_loads_and_a_bad_one_says_what_is_missing() {
        let value = json!({"version": 1, "stage": "/s", "include": "/s/include", "argv": ["cc"], "wrap": [], "prelude": "", "source_name": "func.c",
            "timeout_ms": 1500, "aliases": ["a"], "target": {}, "comparison": {}, "align_branches": true, "rom_offset": 4096, "project_inputs": {}});
        let plan = Plan::from_value(&value).unwrap();
        assert_eq!((plan.timeout, plan.rom_offset, plan.align_branches, plan.max_bytes), (Duration::from_millis(1500), 4096, true, MAX_SOURCE_BYTES));
        let mut bad = value.clone();
        bad["version"] = json!(2);
        assert!(Plan::from_value(&bad).is_err());
        let mut bad = value;
        bad.as_object_mut().unwrap().remove("argv");
        assert!(Plan::from_value(&bad).unwrap_err().contains("argv"));
    }

    struct Recorded {
        seen: Mutex<Vec<String>>,
        answer: Mutex<Verdict>,
    }

    impl Judge for Recorded {
        fn judge(&self, source: &str) -> Verdict {
            self.seen.lock().unwrap().push(source.to_string());
            self.answer.lock().unwrap().clone()
        }
    }

    /// A compiler that is a shell script: it "compiles" by copying the candidate (after the header lines) to the object, or fails
    /// when the candidate says FAIL.
    fn fake(stage: &Path, linker: Linker, answer: Verdict, best: Option<i64>) -> (Arc<Shared>, Arc<Recorded>) {
        let script = stage.join("cc.sh");
        std::fs::write(&script, "#!/bin/sh\ngrep -q FAIL \"$1\" && exit 1\ncp \"$1\" \"$2\"\n").unwrap();
        let _ = Command::new("chmod").arg("+x").arg(&script).status();
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(answer) });
        let judge = plan(stage, &["/bin/sh", script.to_str().unwrap(), "{src}", "{obj}"]);
        (Shared::new(judge, linker, recorder.clone(), best), recorder)
    }

    // The fake "object" is the candidate's text, which is not an ELF file: `needs_unmangle` declines it, so these tests drive the
    // pieces they can without a real object (the real objects are judged by tests/test_deep_judge_plan.py against the app).
    #[test]
    fn refused_and_failing_candidates_have_no_score_and_never_reach_the_app() {
        let stage = scratch("refused");
        let (shared, recorder) = fake(&stage, Box::new(|_| Err("no".into())), Verdict::default(), Some(100));
        assert_eq!(shared.judge_one("int f(void) { asm(\"nop\"); }"), Verdict::default());
        assert_eq!(shared.judge_one("FAIL"), Verdict::default());
        assert!(recorder.seen.lock().unwrap().is_empty());
        assert_eq!((shared.counters.rejected.load(Ordering::Relaxed), shared.counters.failed.load(Ordering::Relaxed)), (1, 1));
        assert!(!stage.join("jobs/1").exists(), "a compile folder is removed");
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn a_renamed_function_and_a_declined_object_are_the_apps_to_judge() {
        let stage = scratch("declined");
        let answer = Verdict { score: Some(12), matched: false, fatal: None };
        let (shared, recorder) = fake(&stage, Box::new(|_| Err("no".into())), answer.clone(), Some(100));
        assert_eq!(shared.judge_one("int old_name(void) { return 1; }"), answer);
        assert_eq!(shared.judge_one("int f(void) { return 2; }"), answer); // the object is not an ELF: declined
        assert_eq!(recorder.seen.lock().unwrap().len(), 2);
        assert_eq!(shared.best(), Some(12), "the app's verdict lowers the best");
        assert_eq!(shared.counters.delegated.load(Ordering::Relaxed), 2);
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn an_improvement_or_a_match_is_judged_again_by_the_app_and_its_verdict_wins() {
        let stage = scratch("improving");
        let answer = Verdict { score: Some(0), matched: true, fatal: None };
        let (shared, recorder) = fake(&stage, Box::new(|_| Ok(Linked { exact: true, score: 0 })), answer.clone(), Some(50));
        // inject the objects the real path would see: bypass the compile by calling the decision directly
        let verdict = {
            let linked = Linked { exact: true, score: 0 };
            if linked.exact || 7 < shared.best().unwrap() { shared.authoritative("x", Some(linked)) } else { unreachable!() }
        };
        assert_eq!(verdict, answer);
        assert_eq!(recorder.seen.lock().unwrap().as_slice(), ["x"]);
        assert_eq!(shared.best(), Some(0));
        assert_eq!(shared.counters.mismatches.load(Ordering::Relaxed), 0);
        // a native score the app disagrees with is counted, and the app's answer is the one returned
        *recorder.answer.lock().unwrap() = Verdict { score: Some(9), matched: false, fatal: None };
        let verdict = shared.authoritative("y", Some(Linked { exact: false, score: 4 }));
        assert_eq!(verdict.score, Some(9));
        assert_eq!(shared.counters.mismatches.load(Ordering::Relaxed), 1);
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn stop_ends_a_compile_and_the_app_judge_together() {
        let stage = scratch("stop");
        let mut slow = plan(&stage, &["/bin/sleep", "30"]);
        slow.timeout = Duration::from_secs(60);
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()) });
        let shared = Shared::new(slow, Box::new(|_| Err("no".into())), recorder, None);
        let worker = {
            let shared = shared.clone();
            std::thread::spawn(move || shared.judge_one("int f;"))
        };
        std::thread::sleep(Duration::from_millis(200));
        let started = Instant::now();
        NativeJudge(shared).stop(Duration::from_millis(300));
        assert_eq!(worker.join().unwrap(), Verdict::default());
        assert!(started.elapsed() < Duration::from_secs(2), "a stop does not wait for the compiler");
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn names_the_unmangler_rewrites_are_recognised_and_unreadable_objects_are_declined() {
        assert!(needs_unmangle(b"not an elf"));
        assert!(MANGLED.is_match("func_00123456__4CPedi") && !MANGLED.is_match("__gnu_compiled_c") && !MANGLED.is_match("func_00123456"));
    }
}
