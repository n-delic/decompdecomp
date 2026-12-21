//! The native judge of `deep-permute --judge rust`: compile a candidate, link it at the function's real address, compare it with
//! the target and score it, all inside the gateway process, so judging runs on every core instead of behind Python's interpreter lock.
//!
//! What is native, per candidate: the source check the app's compiler front end makes (`compiler.check_source`), the compile with
//! the project's own command, the ROM link (`mips_rom::link_bytes`, the code `desktop-judge` runs for the app) and the score
//! (`mips_diff::PreparedComparison::summary`, the numbers `RustJudge._summary` reads). Python prepares one *plan* per function
//! (`app/deep_judge_plan.py`: the compile command with its staged headers, the target, the comparison and the project's ROM inputs),
//! so what runs here is exactly the command and the inputs the app's own judge would use.
//!
//! A Game Boy Advance plan (`processor: arm`) links and scores with deep_arm.rs instead, and answers only misses.
//!
//! What stays Python's, always, for anything that could be kept: a candidate that matches or beats the best is judged again by
//! the app's judge (`--judge-argv`, `deep_judge_worker.py` -> `Search._score`), which writes the attempt, the best source, the
//! diff rows and the match, and whose verdict is the one the search sees. The native score only ever ranks candidates that are not
//! kept, so it can never make a function match. A candidate the native path cannot judge the way Python does (a name the
//! function was renamed from, C++ names in the object, a link the project reader declines) is handed to the same Python judge.
//!
//! Records: a candidate judged here still leaves what `Search._score` leaves behind it (the trial counted under its repair family in
//! `repair_input_effects`, its measured output in the function's saved output history). It is kept in memory (`Shared::record`: the
//! family, the base it was measured against, the best at the time, a fingerprint of what it linked to) and sent in batches to the
//! app's judge process, which writes them with the app's own functions (`app/deep_records.py`): one request for a full batch or a
//! second of them, never one per candidate. `DECOMP_DEEP_JUDGE_RECORDS=off` keeps none. The fingerprint is the one difference from
//! the app's own (it hashes the unlinked object, this the linked code and relocations); see deep_records.py. Not kept: what only
//! the app's process can hold in memory (the search's evidence pool and the last diff rows an agent's brief reads).

use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicI64, AtomicU64, AtomicU8, Ordering};
use std::sync::{Arc, LazyLock, Mutex, OnceLock};
use std::time::{Duration, Instant};

use regex::Regex;
use sha2::{Digest, Sha256};
use serde_json::{json, Value};

use crate::deep_permute::{Judge, JudgeRequest, Verdict};
use crate::{mips_diff, mips_elf, mips_rom, rom_project};

const MAX_SOURCE_BYTES: usize = 256 * 1024;
const NO_BEST: i64 = i64::MAX;
const BATCH_SYNTH_PREFIX: &str = "__decomp_cand_";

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
/// Whether `source` names one of `aliases` (what the function was called before) as an identifier token outside a comment, a string or a
/// character constant: what `function_names.rename_identifiers` replaces, so what the app's judge must rename before it compiles.
/// `func_80028380` inside `func_80028380_overlay_001` is another identifier and is not renamed, so the plain substring test this
/// replaces sent every candidate of an overlay function to the app. The scan follows the app's token pattern
/// (`//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[A-Za-z_]\w*`) at each position; whatever it cannot tell (an unterminated
/// comment or string) is read as the pattern would, a character that starts no token.
pub fn mentions_alias(source: &str, aliases: &[String]) -> bool {
    !alias_spans(source, aliases, true).is_empty()
}

/// `source` with every alias token (as `mentions_alias` finds them) written as `name`: `function_names.canonical_source`, so a
/// candidate saved before a rename is judged here as the app judges it instead of being handed to the app.
pub fn rename_aliases(source: &str, aliases: &[String], name: &str) -> String {
    let mut out = String::with_capacity(source.len());
    let mut last = 0;
    for (start, end) in alias_spans(source, aliases, false) {
        out.push_str(&source[last..start]);
        out.push_str(name);
        last = end;
    }
    out.push_str(&source[last..]);
    out
}

/// Where `source` names one of `aliases` as an identifier token (the scan `mentions_alias` describes); `first`: stop at one.
fn alias_spans(source: &str, aliases: &[String], first: bool) -> Vec<(usize, usize)> {
    let mut spans = Vec::new();
    if !aliases.iter().any(|alias| source.contains(alias.as_str())) {
        return spans;
    }
    let bytes = source.as_bytes();
    let (mut at, end) = (0, bytes.len());
    while at < end {
        let byte = bytes[at];
        if byte == b'/' && at + 1 < end && bytes[at + 1] == b'/' {
            while at < end && bytes[at] != b'\n' {
                at += 1;
            }
            continue;
        }
        if byte == b'/' && at + 1 < end && bytes[at + 1] == b'*' {
            if let Some(close) = source[at + 2..].find("*/") {
                at += 2 + close + 2;
                continue;
            }
        }
        if byte == b'"' || byte == b'\'' {
            let mut look = at + 1;
            let mut closed = false;
            while look < end {
                if bytes[look] == b'\\' && look + 1 < end {
                    look += 2;
                } else if bytes[look] == byte {
                    closed = true;
                    break;
                } else {
                    look += 1;
                }
            }
            if closed {
                at = look + 1;
                continue;
            }
        }
        if byte.is_ascii_alphabetic() || byte == b'_' {
            let start = at;
            while at < end && (bytes[at].is_ascii_alphanumeric() || bytes[at] == b'_' || bytes[at] >= 0x80) {
                at += 1;
            }
            let token = &source[start..at];
            if aliases.iter().any(|alias| alias == token) {
                spans.push((start, at));
                if first {
                    return spans;
                }
            }
            continue;
        }
        at += 1;
    }
    spans
}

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

// `elfobj._GCC2_MANGLED`, `_SNC_LENGTHS` and `rom.symbols.AUTO_NAME`: what `unmangle` reads and which names are the game's own.
static GCC2_MANGLED: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^([A-Za-z_]\w*?)__(?:[FQCtH]|\d)").unwrap());
const SNC_LENGTHS: &str = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
static AUTO_NAME: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^(?:func|D|B|jtbl|L|RO|STR|FLT|DBL|bss|data|sub|gUnknown|unk|off|dword|word|byte|loc)_([0-9A-Fa-f]{1,8})(?:_(?:overlay_[0-9]{3}|ovl_[0-9]{2,3}))?$").unwrap()
});

/// `elfobj.unmangle` with the app's ROM link's `known` (`rom.match`: a name of the game's symbols, or an automatic one): the object
/// with each C++ name that stands for one of the game's written as that name. `None`: the object cannot be read here, so the app
/// judges it. Until this, any `$` or `__` name (a GCC local label, a libgcc helper) sent the candidate to the app.
pub fn unmangle(object: &[u8], names: &serde_json::Map<String, Value>) -> Option<Vec<u8>> {
    unmangle_with(object, |name| names.contains_key(name))
}

fn unmangle_set(object: &[u8], names: &HashSet<String>) -> Option<Vec<u8>> {
    unmangle_with(object, |name| names.contains(name))
}

fn unmangle_with(object: &[u8], has_name: impl Fn(&str) -> bool) -> Option<Vec<u8>> {
    let has = |needle: &[u8]| object.windows(needle.len()).any(|window| window == needle);
    if !has(b"__") && !has(b"_Z") && !has(b"$") {
        return Some(object.to_vec());
    }
    let known = |name: &str| has_name(name) || AUTO_NAME.is_match(name);
    let elf = mips_elf::Elf::read(object)?;
    let symtab = elf.section(".symtab")?;
    let section = elf.sections.get(symtab)?;
    if section.stride != 16 || section.size % 16 != 0 {
        return None;
    }
    let strings = elf.sections.get(section.link)?.offset;
    let entries = object.get(section.offset..section.offset.checked_add(section.size)?)?;
    let mut out: Option<Vec<u8>> = None;
    for entry in entries.chunks_exact(16) {
        let at = strings.checked_add(elf.word(&entry[..4]) as usize)?;
        let tail = object.get(at..)?;
        let name = std::str::from_utf8(&tail[..tail.iter().position(|&b| b == 0)?]).ok()?;
        if name.is_empty() || name.starts_with(BATCH_SYNTH_PREFIX) || known(name) {
            continue;
        }
        let dollar = name.replace('$', "_");
        let new: Option<&str> = if name.contains('$') && known(&dollar) {
            Some(&dollar)
        } else if let Some(found) = GCC2_MANGLED.captures(name).filter(|found| known(&found[1])) {
            Some(found.get(1).unwrap().as_str())
        } else if let Some(rest) = name.strip_prefix("_Z") {
            itanium_name(rest, &known)
        } else if name.starts_with("__0") {
            snc_name(name, &known)
        } else {
            None
        };
        if let Some(new) = new {
            let out = out.get_or_insert_with(|| object.to_vec());
            out[at..at + new.len()].copy_from_slice(new.as_bytes());
            out[at + new.len()] = 0;
        }
    }
    Some(out.unwrap_or_else(|| object.to_vec()))
}

/// The first `<length><identifier>` in an Itanium name (after `_Z`) that is one of the game's names (`elfobj.unmangle`).
fn itanium_name<'a>(rest: &'a str, known: &impl Fn(&str) -> bool) -> Option<&'a str> {
    let bytes = rest.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        let digits = bytes[i..].iter().take_while(|b| b.is_ascii_digit()).count();
        if digits == 0 {
            i += 1;
            continue;
        }
        let n: usize = rest[i..i + digits].parse().ok()?;
        i += digits;
        let candidate = rest.get(i..(i + n).min(rest.len()))?;
        if known(candidate) {
            return Some(candidate);
        }
        i += n;
    }
    None
}

/// SNC's `__0` names: a length letter, then the identifier (`elfobj.unmangle`).
fn snc_name<'a>(name: &'a str, known: &impl Fn(&str) -> bool) -> Option<&'a str> {
    let bytes = name.as_bytes();
    let mut i = 4;
    while i < bytes.len() {
        let n = SNC_LENGTHS.find(bytes[i] as char).map(|n| n as i64).unwrap_or(-1);
        if n > 0 {
            let n = n as usize;
            if let Some(candidate) = name.get(i + 1..(i + 1 + n).min(name.len())) {
                if known(candidate) {
                    return Some(candidate);
                }
            }
        }
        i += 1 + n.max(0) as usize;
    }
    None
}

/// Whether the object holds a name `elfobj.unmangle` might change, or cannot be read here: Python judges it.
pub fn needs_unmangle(object: &[u8]) -> bool {
    let Some(elf) = mips_elf::Elf::read(object) else { return true };
    let Some(symtab) = elf.section(".symtab") else { return true };
    let Some(symbols) = elf.symbols(symtab) else { return true };
    symbols
        .iter()
        .filter(|symbol| !symbol.name.starts_with(BATCH_SYNTH_PREFIX))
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
    /// Optional direct compiler steps (`cpp -> cc1 -> as` from `direct_gcc.py`) with `{src}`, `{obj}`, `{include}`, `{root}` placeholders.
    /// Used instead of `argv` for `source_name` (non-objdiff); C++ retries (`func.cpp`) fall back to `argv`.
    pub direct_steps: Vec<Vec<String>>,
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
    /// A C source the compiler cannot compile is retried by the app as C++ (a toolchain that compiles C++ too, `compiler.build`): the
    /// native path keeps what compiles as C (the app's result, unchanged) and hands every failure of the C compile to the app.
    pub cplusplus_retry: bool,
    /// The processor this plan's target is linked for: `mips` (the default), `arm` (deep_arm.rs) or `objdiff` (deep_objdiff.rs: a
    /// project-mode function, compared with objdiff instead of linked at a ROM address).
    pub processor: String,
    /// The project-mode plan's own block (`processor: "objdiff"`).
    pub objdiff: Option<crate::deep_objdiff::ObjdiffPlan>,
    /// The `context_versions.version` the staged `context.h` was read from (used when committing non-matching improvements natively).
    pub context_version: Option<i64>,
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
        let direct_steps = match value.get("direct_steps") {
            Some(Value::Array(steps)) => steps
                .iter()
                .map(|step| {
                    step.as_array()
                        .ok_or_else(|| "`direct_steps` holds a non-array".to_string())?
                        .iter()
                        .map(|word| word.as_str().map(str::to_string).ok_or_else(|| "`direct_steps` holds a non-string".to_string()))
                        .collect::<Result<Vec<String>, String>>()
                })
                .collect::<Result<Vec<Vec<String>>, String>>()?,
            _ => vec![],
        };
        Ok(Plan {
            stage: PathBuf::from(text("stage")?),
            include: text("include")?,
            argv: words("argv")?,
            direct_steps,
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
            cplusplus_retry: value["cplusplus_retry"].as_bool().unwrap_or(false),
            processor: value["processor"].as_str().unwrap_or("mips").to_string(),
            objdiff: match value.get("objdiff") {
                Some(block) if block.is_object() => Some(crate::deep_objdiff::ObjdiffPlan::from_value(block)?),
                _ => None,
            },
            context_version: value["context_version"].as_i64(),
        })
    }

    /// The file the compiler reads for `source`: the ROM plans' prelude, header and `#line`, or a project's unit file with the
    /// candidate spliced in. `Err`: the candidate is not one this plan can place, and the app's judge judges it.
    fn candidate_file(&self, source: &str, name: &str) -> Result<String, String> {
        match &self.objdiff {
            Some(objdiff) => objdiff.splice(source),
            None => Ok(self.file_as(source, name)),
        }
    }

    /// Where the compiler finds the candidate for the job folder `job`.
    fn candidate_path(&self, job: &Path, name: &str) -> PathBuf {
        match &self.objdiff {
            Some(objdiff) => objdiff.temp_source(job),
            None => job.join(name),
        }
    }

    /// The compile command for one job folder, `{src}`/`{obj}`/`{include}` filled in as `compiler._compile_as` does.
    pub fn command(&self, job: &Path) -> Vec<String> {
        self.command_for(job, &self.source_name)
    }

    /// The compile command for the candidate saved as `name` (the plan's own, or `func.cpp` for the C++ retry).
    pub fn command_for(&self, job: &Path, name: &str) -> Vec<String> {
        let root = job.to_string_lossy();
        let source = self.candidate_path(job, name).to_string_lossy().into_owned();
        let object = format!("{root}/func.o");
        let mut argv: Vec<String> = self.wrap.clone();
        argv.extend(self.fill(&self.argv, &root, &source, &object));
        argv
    }

    /// The compile steps for `name`: `direct_steps` (skipping the `gcc` driver) when present for the primary C source of a ROM plan,
    /// otherwise `command_for` followed by any `post_commands`.
    pub fn compile_steps(&self, job: &Path, name: &str) -> Vec<Vec<String>> {
        if !self.direct_steps.is_empty() && self.objdiff.is_none() && name == self.source_name {
            let root = job.to_string_lossy();
            let source = self.candidate_path(job, name).to_string_lossy().into_owned();
            let object = format!("{root}/func.o");
            return self
                .direct_steps
                .iter()
                .map(|step| {
                    let mut argv = self.wrap.clone();
                    argv.extend(self.fill(step, &root, &source, &object));
                    argv
                })
                .collect();
        }
        std::iter::once(self.command_for(job, name)).chain(self.post_commands(job, name)).collect()
    }

    /// `words` with `{src}`, `{obj}`, `{include}` and `{root}` filled in; `{obj}` also inside a word (`-o={obj}`, `{obj}.s`: an objdiff
    /// plan's object flag and the object's intermediate files).
    fn fill(&self, words: &[String], root: &str, source: &str, object: &str) -> Vec<String> {
        words
            .iter()
            .map(|word| match word.as_str() {
                "{src}" => source.to_string(),
                "{include}" => self.include.clone(),
                "{root}" => root.to_string(),
                other => other.replace("{obj}", object).replace("{include}", &self.include).replace("{root}", root),
            })
            .collect()
    }

    /// The commands an objdiff plan's compile runs after the compiler, filled in for the job folder `job`.
    pub fn post_commands(&self, job: &Path, name: &str) -> Vec<Vec<String>> {
        let Some(objdiff) = &self.objdiff else { return vec![] };
        let root = job.to_string_lossy();
        let source = self.candidate_path(job, name).to_string_lossy().into_owned();
        let object = format!("{root}/func.o");
        objdiff.post.iter().map(|step| self.fill(step, &root, &source, &object)).collect()
    }

    /// Where each step of an objdiff plan's compile writes its standard output (`None`: the compile log), filled in for `job`.
    pub fn step_outputs(&self, job: &Path, name: &str) -> Vec<Option<String>> {
        let Some(objdiff) = &self.objdiff else { return vec![] };
        let root = job.to_string_lossy();
        let source = self.candidate_path(job, name).to_string_lossy().into_owned();
        let object = format!("{root}/func.o");
        objdiff.stdout.iter().map(|path| path.as_ref().map(|path| self.fill(std::slice::from_ref(path), &root, &source, &object).remove(0))).collect()
    }

    /// The file the compiler reads: the prelude, the staged header and the candidate's lines numbered from 1.
    pub fn file(&self, source: &str) -> String {
        self.file_as(source, &self.source_name)
    }

    fn file_as(&self, source: &str, name: &str) -> String {
        format!("{}#include \"context.h\"\n#line 1 \"{name}\"\n{source}\n", self.prelude)
    }
}

// ---- skip-cpp prelude & cc1|as piping ----------------------------------------------------------------------------------------

fn env_flag_default_on(name: &str) -> bool {
    match std::env::var(name) {
        Ok(val) => !matches!(val.trim().to_ascii_lowercase().as_str(), "0" | "off" | "false" | "no"),
        Err(_) => true,
    }
}

fn configured_batch_size() -> usize {
    if !env_flag_default_on("DECOMP_RUST_BATCH_COMPILE") {
        return 1;
    }
    std::env::var("DECOMP_RUST_BATCH_SIZE")
        .ok()
        .and_then(|val| val.trim().parse::<usize>().ok())
        .unwrap_or(8)
        .clamp(1, 32)
}

/// Pre-preprocessed `prelude + #include "context.h" + #line 1 "<source_name>"` cached once per `Shared` (turn),
/// together with all `#define` macro names in scope (from `cpp -dM`) so macro-free candidates can skip `cpp`.
/// `segments` holds `prelude.i` split at occurrences of the probe source path so each slot can splice its own
/// `written` path with zero scanning, keeping even ELF `.file` (`STT_FILE`) symbols byte-for-byte identical.
pub(crate) struct PreprocessedPrelude {
    pub segments: Vec<Vec<u8>>,
    pub total_len: usize,
    pub macros: HashSet<String>,
    /// True when `cc1` expects CRLF line endings (original SN64 `cc1n64.exe`).
    pub crlf: bool,
    /// One-time byte-for-byte self-verification against full `cpp`: 0 = unverified, 1 = verified, 2 = disabled.
    pub verified: AtomicU8,
}

impl PreprocessedPrelude {
    pub(crate) fn new(bytes: Vec<u8>, probe_src: Option<&[u8]>, macros: HashSet<String>, crlf: bool) -> Self {
        let total_len = bytes.len();
        let segments = match probe_src {
            Some(needle) if !needle.is_empty() => {
                let mut parts = Vec::new();
                let mut start = 0;
                while let Some(rel) = bytes[start..].windows(needle.len()).position(|w| w == needle) {
                    parts.push(bytes[start..start + rel].to_vec());
                    start += rel + needle.len();
                }
                parts.push(bytes[start..].to_vec());
                parts
            }
            _ => vec![bytes],
        };
        Self { segments, total_len, macros, crlf, verified: AtomicU8::new(0) }
    }

    fn build_input(&self, stripped_source: &str, written: &Path) -> Vec<u8> {
        let written_str = written.to_string_lossy();
        let written_bytes = written_str.as_bytes();
        let mut out = Vec::with_capacity(self.total_len + stripped_source.len() + 64);
        for (idx, seg) in self.segments.iter().enumerate() {
            if idx > 0 {
                out.extend_from_slice(written_bytes);
            }
            out.extend_from_slice(seg);
        }
        if self.crlf {
            out.extend_from_slice(&crate::sn64::lf_to_crlf_bytes(stripped_source.as_bytes()));
            out.extend_from_slice(b"\r\n");
        } else {
            out.extend_from_slice(stripped_source.as_bytes());
            out.push(b'\n');
        }
        out
    }
}

/// Per-`Shared` (per-turn) compile fast-path state: lazily initialized pre-preprocessed prelude and one-time
/// self-verification flags for skip-`cpp`, `cc1 | as` piping, and multi-candidate batch compilation.
#[derive(Default)]
struct CompileCache {
    prelude: OnceLock<Option<PreprocessedPrelude>>,
    /// 0 = unverified, 1 = verified byte-identical, 2 = disabled.
    pipe_cc1_as: AtomicU8,
    /// 0 = unverified, 1 = verified byte-identical, 2 = disabled.
    batch_verified: AtomicU8,
}

/// Parse `cpp -dM` output (`#define NAME ...` / `#define NAME(args) ...`) into the set of all macro names in scope,
/// plus built-in preprocessor macros that `cpp -dM` may omit.
pub(crate) fn parse_defined_macros(dm_output: &[u8]) -> HashSet<String> {
    let mut macros = HashSet::new();
    for builtin in [
        "__LINE__",
        "__FILE__",
        "__DATE__",
        "__TIME__",
        "__STDC__",
        "__STDC_VERSION__",
        "__BASE_FILE__",
        "__INCLUDE_LEVEL__",
        "__COUNTER__",
        "defined",
    ] {
        macros.insert(builtin.to_string());
    }
    let text = String::from_utf8_lossy(dm_output);
    for raw_line in text.lines() {
        let line = raw_line.trim_start();
        let Some(rest) = line.strip_prefix('#') else { continue };
        let rest = rest.trim_start();
        let Some(rest) = rest.strip_prefix("define") else { continue };
        if !rest.starts_with(|c: char| c.is_ascii_whitespace()) {
            continue;
        }
        let rest = rest.trim_start();
        let end = rest
            .bytes()
            .take_while(|b| b.is_ascii_alphanumeric() || *b == b'_')
            .count();
        if end > 0 {
            macros.insert(rest[..end].to_string());
        }
    }
    macros
}

/// Strip `/* ... */` and `// ...` comments from `source` if and only if `source` requires no C preprocessing:
/// no `#` directives outside comments/strings, no `??` trigraphs, no `\\\n` / `\\\r\n` line continuations,
/// no unterminated comments or string/char literals, and no identifier token in `macros`.
/// Returns `None` if `cpp` must be run.
pub(crate) fn strip_comments_if_cpp_free(source: &str, macros: &HashSet<String>) -> Option<String> {
    if source.contains("??") {
        return None;
    }
    let bytes = source.as_bytes();
    let end = bytes.len();
    let mut out = Vec::with_capacity(end);
    let mut at = 0;
    while at < end {
        let b = bytes[at];
        if b == b'\\' && at + 1 < end && (bytes[at + 1] == b'\n' || bytes[at + 1] == b'\r') {
            return None;
        }
        // Line comment `// ...`
        if b == b'/' && at + 1 < end && bytes[at + 1] == b'/' {
            at += 2;
            while at < end && bytes[at] != b'\n' {
                if bytes[at] == b'\\' && at + 1 < end && (bytes[at + 1] == b'\n' || bytes[at + 1] == b'\r') {
                    return None;
                }
                at += 1;
            }
            continue;
        }
        // Block comment `/* ... */`: replace with a single space plus any embedded newlines to preserve token separation & line numbers.
        if b == b'/' && at + 1 < end && bytes[at + 1] == b'*' {
            at += 2;
            out.push(b' ');
            let mut closed = false;
            while at < end {
                if bytes[at] == b'\\' && at + 1 < end && (bytes[at + 1] == b'\n' || bytes[at + 1] == b'\r') {
                    return None;
                }
                if bytes[at] == b'*' && at + 1 < end && bytes[at + 1] == b'/' {
                    at += 2;
                    closed = true;
                    break;
                }
                if bytes[at] == b'\n' {
                    out.push(b'\n');
                }
                at += 1;
            }
            if !closed {
                return None;
            }
            continue;
        }
        // String or char literal
        if b == b'"' || b == b'\'' {
            let quote = b;
            out.push(b);
            at += 1;
            let mut closed = false;
            while at < end {
                let c = bytes[at];
                if c == b'\\' {
                    if at + 1 >= end || bytes[at + 1] == b'\n' || bytes[at + 1] == b'\r' {
                        return None;
                    }
                    out.push(c);
                    out.push(bytes[at + 1]);
                    at += 2;
                    continue;
                }
                if c == b'\n' {
                    return None;
                }
                out.push(c);
                at += 1;
                if c == quote {
                    closed = true;
                    break;
                }
            }
            if !closed {
                return None;
            }
            continue;
        }
        // Any `#` outside comments and strings requires `cpp`
        if b == b'#' {
            return None;
        }
        // Identifier token: check against `macros`
        if b.is_ascii_alphabetic() || b == b'_' {
            let start = at;
            at += 1;
            while at < end && (bytes[at].is_ascii_alphanumeric() || bytes[at] == b'_') {
                at += 1;
            }
            let ident = &source[start..at];
            if macros.contains(ident) {
                return None;
            }
            out.extend_from_slice(&bytes[start..at]);
            continue;
        }
        out.push(b);
        at += 1;
    }
    String::from_utf8(out).ok()
}

fn is_direct_gcc_3step(plan: &Plan, name: &str) -> bool {
    if plan.direct_steps.len() != 3 || plan.objdiff.is_some() || name != plan.source_name {
        return false;
    }
    let Some(first_prog) = plan.direct_steps[0].first() else { return false };
    match Path::new(first_prog).file_name().and_then(|n| n.to_str()) {
        Some("cpp" | "cccp") => true,
        // The preprocessor built into `cc1`: agbcc's steps preprocess with the Arm GNU toolchain's `cc1 -E`.
        Some("cc1") => plan.direct_steps[0].iter().any(|word| word == "-E"),
        _ => false,
    }
}

fn is_sn64_c_plan(plan: &Plan) -> bool {
    if !plan.direct_steps.is_empty() || plan.objdiff.is_some() || !plan.wrap.is_empty() {
        return false;
    }
    let Some((program, rest)) = plan.argv.split_first() else { return false };
    is_in_process_sn64(plan, program, rest, &None)
}

/// Detect IDO (`ido-5.3` / `ido-7.1`) C plans: plain `cc` driver with sibling `cfe` binary and `func.c`.
/// IDO's `cfe` integrates preprocessing in-process (no separate `cpp` subprocess), so batching multiple
/// candidates into one `func.c` amortizes `cc`/`cfe`/`uopt`/`ugen`/`as1` startup and `context.h` parsing
/// while still expanding macros from `context.h`.
fn is_ido_c_plan(plan: &Plan) -> bool {
    if !plan.direct_steps.is_empty() || plan.objdiff.is_some() || !plan.wrap.is_empty() {
        return false;
    }
    if plan.source_name != "func.c" {
        return false;
    }
    let Some(program) = plan.argv.first() else { return false };
    let path = Path::new(program);
    let Some(name) = path.file_name().and_then(|n| n.to_str()) else { return false };
    let lower = name.to_ascii_lowercase();
    let stem = lower.strip_suffix(".exe").unwrap_or(&lower);
    if stem != "cc" {
        return false;
    }
    path.parent()
        .is_some_and(|dir| dir.join("cfe").is_file() || dir.join("cfe.exe").is_file())
}

/// Check if a comment/directive/macro-free candidate `stripped` is safe for multi-candidate batch compilation
/// and rename its single top-level occurrence of `target_name` to `synth_name`.
///
/// Rejects (`None`):
/// - any `static` identifier token at top level (brace depth 0),
/// - missing or multiple occurrences of `target_name` (recursive calls, forward declarations, self-pointers),
/// - unbalanced braces or unterminated string/character literals.
pub(crate) fn prepare_batch_candidate(stripped: &str, target_name: &str, synth_name: &str) -> Option<String> {
    if target_name.is_empty() {
        return None;
    }
    let bytes = stripped.as_bytes();
    let end = bytes.len();
    let mut at = 0usize;
    let mut depth: i32 = 0;
    let mut target_span: Option<(usize, usize)> = None;
    while at < end {
        let b = bytes[at];
        if b == b'"' || b == b'\'' {
            let quote = b;
            at += 1;
            let mut closed = false;
            while at < end {
                if bytes[at] == b'\\' && at + 1 < end {
                    at += 2;
                    continue;
                }
                if bytes[at] == quote {
                    at += 1;
                    closed = true;
                    break;
                }
                at += 1;
            }
            if !closed {
                return None;
            }
            continue;
        }
        if b == b'{' {
            depth += 1;
            at += 1;
            continue;
        }
        if b == b'}' {
            depth -= 1;
            if depth < 0 {
                return None;
            }
            at += 1;
            continue;
        }
        if b.is_ascii_alphabetic() || b == b'_' {
            let start = at;
            at += 1;
            while at < end && (bytes[at].is_ascii_alphanumeric() || bytes[at] == b'_') {
                at += 1;
            }
            let ident = &stripped[start..at];
            if depth == 0 && ident == "static" {
                return None;
            }
            if ident == target_name {
                if depth != 0 || target_span.is_some() {
                    return None;
                }
                target_span = Some((start, at));
            }
            continue;
        }
        at += 1;
    }
    if depth != 0 {
        return None;
    }
    let (start, span_end) = target_span?;
    let mut out = String::with_capacity(stripped.len() + synth_name.len());
    out.push_str(&stripped[..start]);
    out.push_str(synth_name);
    out.push_str(&stripped[span_end..]);
    Some(out)
}

/// Build piped `(cc1_argv, as_argv)` from a 3-step `direct_steps` compile where `cc1` writes to `-o -` (stdout)
/// and `as` reads assembly from stdin (with `func_s` removed from its arguments).
fn build_piped_cc1_as(cc1_argv: &[String], as_argv: &[String], func_s: &str) -> Option<(Vec<String>, Vec<String>)> {
    let mut cc1_out = cc1_argv.to_vec();
    let mut cc1_replaced = 0usize;
    for i in 0..cc1_out.len().saturating_sub(1) {
        if cc1_out[i] == "-o" && cc1_out[i + 1] == func_s {
            cc1_out[i + 1] = "-".to_string();
            cc1_replaced += 1;
        }
    }
    if cc1_replaced != 1 {
        return None;
    }
    let mut as_out = Vec::with_capacity(as_argv.len());
    let mut as_removed = 0usize;
    let mut prev_is_o = false;
    for arg in as_argv {
        if !prev_is_o && arg == func_s {
            as_removed += 1;
            prev_is_o = false;
            continue;
        }
        prev_is_o = arg == "-o";
        as_out.push(arg.clone());
    }
    if as_removed != 1 {
        return None;
    }
    Some((cc1_out, as_out))
}

/// Pre-preprocess `plan.prelude + #include "context.h" + #line 1 "<source_name>"` once for a 3-step `direct_steps` plan
/// and run `cpp -dM` to collect every defined macro name in scope.
fn prepare_direct_prelude(plan: &Plan, deadline: Instant, stopped: &AtomicBool) -> Option<PreprocessedPrelude> {
    if !is_direct_gcc_3step(plan, &plan.source_name) {
        return None;
    }
    // Step 1 (`cc1`) must read `{root}/func.i`.
    if !plan.direct_steps[1].iter().any(|w| w.ends_with("func.i")) {
        return None;
    }
    let probe_dir = plan.stage.join("prelude_probe");
    std::fs::create_dir_all(&probe_dir).ok()?;
    struct Cleanup<'a>(&'a Path);
    impl Drop for Cleanup<'_> {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(self.0);
        }
    }
    let _cleanup = Cleanup(&probe_dir);

    let prelude_src = format!("{}#include \"context.h\"\n#line 1 \"{}\"\n", plan.prelude, plan.source_name);
    let src_path = probe_dir.join(&plan.source_name);
    std::fs::write(&src_path, &prelude_src).ok()?;

    let steps = plan.compile_steps(&probe_dir, &plan.source_name);
    let cpp_argv = steps.first()?;
    let (program, rest) = cpp_argv.split_first()?;
    let mut child = Command::new(program);
    crate::compiler_tmp::private_tmp(&mut child, &probe_dir);
    crate::compiler_group::own_group(&mut child);
    let mut child = child
        .args(rest)
        .current_dir(&probe_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let status = wait_child(&mut child, deadline, stopped).ok()??;
    if !status.success() {
        return None;
    }
    let func_i = probe_dir.join("func.i");
    let prelude_bytes = std::fs::read(&func_i).ok()?;

    // Run `cpp -dM` on the same prelude to collect all defined macro names.
    let _ = std::fs::remove_file(&func_i);
    let mut dm_argv = cpp_argv.clone();
    let insert_at = plan.wrap.len() + 1;
    if insert_at > dm_argv.len() {
        return None;
    }
    dm_argv.insert(insert_at, "-dM".to_string());
    let (dm_prog, dm_rest) = dm_argv.split_first()?;
    let mut dm_child = Command::new(dm_prog);
    crate::compiler_tmp::private_tmp(&mut dm_child, &probe_dir);
    crate::compiler_group::own_group(&mut dm_child);
    let mut dm_child = dm_child
        .args(dm_rest)
        .current_dir(&probe_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let dm_status = wait_child(&mut dm_child, deadline, stopped).ok()??;
    if !dm_status.success() {
        return None;
    }
    let dm_bytes = std::fs::read(&func_i).ok()?;
    let macros = parse_defined_macros(&dm_bytes);

    let probe_src_str = src_path.to_string_lossy().into_owned();
    Some(PreprocessedPrelude::new(prelude_bytes, Some(probe_src_str.as_bytes()), macros, false))
}

// ---- compiling ---------------------------------------------------------------------------------------------------------------

pub enum Compiled {
    Object { bytes: Vec<u8>, asm_hash: Option<[u8; 32]> },
    /// Solo SN64 compile matched a previously seen non-exact `.sn.s` assembly hash: skip `asn64`, `psyq-obj-parser`, link & diff.
    AsmDedupHit(Linked),
    /// The compiler said no (or timed out, or the stop came): the candidate has no score, as in Python.
    /// `deterministic`: true when the compiler rejected the source (safe to cache); false on timeout or external stop.
    Failed { deterministic: bool },
}

/// With `DECOMP_DEEP_JUDGE_TRACE`, say why a candidate did not compile (the compiler's own words, which the folder's removal would lose).
fn why_failed(job: &Path, how: &str) {
    if std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some() {
        let log = std::fs::read_to_string(job.join("compile.log")).unwrap_or_default();
        eprintln!("deep judge: did not compile ({how}): {}", log.trim().chars().take(240).collect::<String>().replace('\n', " | "));
    }
}

/// Compile a candidate as the app's `compiler.build` does: as the plan says, and, for a toolchain that compiles C++ too, a C source
/// that fails (not a timeout or a stop) once more as `func.cpp` with the same command. Either failure is "did not compile", as in
/// the app (which keeps the C++ log only for its message), so the retry needs no Python: before, every such failure went to the
/// app's judge, which started a Python judge process for nearly every search of a C++-capable N64 game.
#[cfg(test)]
fn compile(plan: &Plan, source: &str, job: &Path, stopped: &AtomicBool) -> Result<Compiled, String> {
    compile_with_cache(plan, source, job, stopped, None, None)
}

fn compile_with_cache(
    plan: &Plan,
    source: &str,
    job: &Path,
    stopped: &AtomicBool,
    cache: Option<&CompileCache>,
    asm_cache: Option<&AsmCache>,
) -> Result<Compiled, String> {
    if !job.is_dir() {
        std::fs::create_dir_all(job).map_err(|error| format!("cannot make {}: {error}", job.display()))?;
    }
    match compile_as(plan, source, job, stopped, &plan.source_name, cache, asm_cache)? {
        Attempt::Failed { retry: true } if plan.cplusplus_retry => {
            let retried = compile_as(plan, source, job, stopped, "func.cpp", None, None)?;
            let _ = std::fs::remove_file(job.join("func.cpp"));
            match retried {
                Attempt::Object { bytes, asm_hash } => Ok(Compiled::Object { bytes, asm_hash }),
                Attempt::AsmDedupHit(linked) => Ok(Compiled::AsmDedupHit(linked)),
                Attempt::Failed { retry } => Ok(Compiled::Failed { deterministic: retry }),
            }
        }
        Attempt::Object { bytes, asm_hash } => Ok(Compiled::Object { bytes, asm_hash }),
        Attempt::AsmDedupHit(linked) => Ok(Compiled::AsmDedupHit(linked)),
        Attempt::Failed { retry } => Ok(Compiled::Failed { deterministic: retry }),
    }
}

enum Attempt {
    Object { bytes: Vec<u8>, asm_hash: Option<[u8; 32]> },
    AsmDedupHit(Linked),
    /// `retry`: the compiler said no (a timeout or a stop is not retried, as in the app).
    Failed { retry: bool },
}

fn compile_as(
    plan: &Plan,
    source: &str,
    job: &Path,
    stopped: &AtomicBool,
    name: &str,
    cache: Option<&CompileCache>,
    asm_cache: Option<&AsmCache>,
) -> Result<Attempt, String> {
    let written = plan.candidate_path(job, name);
    let result = compile_written(plan, source, job, stopped, name, &written, cache, asm_cache);
    if plan.objdiff.is_some() {
        let _ = std::fs::remove_file(&written); // (it sat beside the project's real source: nothing of it stays)
    }
    result
}

/// Wait for `child` to exit without polling lag, while still enforcing `deadline` and `stopped`.
/// On macOS, uses a thread-local `kqueue` with `EVFILT_PROC | NOTE_EXIT` (50 ms check window for `stopped`, instant wakeup on exit).
#[cfg(target_os = "macos")]
fn wait_child(child: &mut std::process::Child, deadline: Instant, stopped: &AtomicBool) -> Result<Option<std::process::ExitStatus>, String> {
    use std::ffi::c_void;
    #[repr(C)]
    #[derive(Clone, Copy)]
    struct KEvent {
        ident: usize,
        filter: i16,
        flags: u16,
        fflags: u32,
        data: isize,
        udata: *mut c_void,
    }
    #[repr(C)]
    struct Timespec {
        tv_sec: isize,
        tv_nsec: isize,
    }
    extern "C" {
        fn kqueue() -> i32;
        fn kevent(kq: i32, changelist: *const KEvent, nchanges: i32, eventlist: *mut KEvent, nevents: i32, timeout: *const Timespec) -> i32;
        fn close(fd: i32) -> i32;
    }
    const EVFILT_PROC: i16 = -5;
    const EV_ADD: u16 = 0x0001;
    const EV_ONESHOT: u16 = 0x0010;
    const NOTE_EXIT: u32 = 0x8000_0000;

    struct KqFd(i32);
    impl Drop for KqFd {
        fn drop(&mut self) {
            if self.0 >= 0 {
                unsafe { close(self.0); }
            }
        }
    }
    thread_local! {
        static KQ: KqFd = KqFd(unsafe { kqueue() });
    }

    if let Some(status) = child.try_wait().map_err(|error| format!("waiting for the compiler failed: {error}"))? {
        return Ok(Some(status));
    }
    let pid = child.id() as usize;
    let kq = KQ.with(|k| k.0);
    if kq < 0 {
        return wait_child_poll(child, deadline, stopped);
    }
    let mut registered = false;
    loop {
        let now = Instant::now();
        if now >= deadline || stopped.load(Ordering::Relaxed) {
            crate::compiler_group::stop(child);
            return Ok(None);
        }
        let slice = (deadline - now).min(Duration::from_millis(50));
        let ts = Timespec { tv_sec: slice.as_secs() as isize, tv_nsec: slice.subsec_nanos() as isize };
        let change = KEvent {
            ident: pid,
            filter: EVFILT_PROC,
            flags: EV_ADD | EV_ONESHOT,
            fflags: NOTE_EXIT,
            data: 0,
            udata: std::ptr::null_mut(),
        };
        let mut out = KEvent { ident: 0, filter: 0, flags: 0, fflags: 0, data: 0, udata: std::ptr::null_mut() };
        let (chg_ptr, nchg) = if registered { (std::ptr::null(), 0) } else { (&change as *const KEvent, 1) };
        let n = unsafe { kevent(kq, chg_ptr, nchg, &mut out as *mut KEvent, 1, &ts as *const Timespec) };
        registered = true;
        if let Some(status) = child.try_wait().map_err(|error| format!("waiting for the compiler failed: {error}"))? {
            return Ok(Some(status));
        }
        if n > 0 {
            // NOTE_EXIT or EV_ERROR (e.g. ESRCH because child already exited) fired: try_wait above or next iteration catches it.
            registered = false;
        }
    }
}

#[cfg(not(target_os = "macos"))]
fn wait_child(child: &mut std::process::Child, deadline: Instant, stopped: &AtomicBool) -> Result<Option<std::process::ExitStatus>, String> {
    wait_child_poll(child, deadline, stopped)
}

fn wait_child_poll(child: &mut std::process::Child, deadline: Instant, stopped: &AtomicBool) -> Result<Option<std::process::ExitStatus>, String> {
    let mut poll_us = 100u64;
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return Ok(Some(status)),
            Ok(None) => {}
            Err(error) => return Err(format!("waiting for the compiler failed: {error}")),
        }
        if Instant::now() >= deadline || stopped.load(Ordering::Relaxed) {
            crate::compiler_group::stop(child);
            return Ok(None);
        }
        std::thread::sleep(Duration::from_micros(poll_us));
        poll_us = (poll_us * 2).min(1_000);
    }
}

fn is_in_process_sn64(plan: &Plan, program: &str, rest: &[String], output: &Option<String>) -> bool {
    if !plan.wrap.is_empty() || output.is_some() || rest.first().map(String::as_str) != Some("sn64") {
        return false;
    }
    let path = Path::new(program);
    if let Some(name) = path.file_name().and_then(|n| n.to_str()) {
        let lower = name.to_ascii_lowercase();
        let stem = lower.strip_suffix(".exe").unwrap_or(&lower);
        if matches!(stem, "decomp-mcp-gateway" | "rust-deep-lanes" | "rust-deep-permute" | "rust-sn64" | "sn64") {
            return true;
        }
    }
    static SELF_EXE: LazyLock<Option<PathBuf>> = LazyLock::new(|| {
        std::env::current_exe().ok().and_then(|p| std::fs::canonicalize(p).ok())
    });
    if let (Some(self_exe), Ok(prog_exe)) = (SELF_EXE.as_ref(), std::fs::canonicalize(path)) {
        return *self_exe == prog_exe;
    }
    false
}

#[allow(clippy::too_many_arguments)]
fn run_single_step(
    argv: &[String],
    cwd: &Path,
    deadline: Instant,
    started: Instant,
    stopped: &AtomicBool,
    trace: bool,
    log_file: &mut Option<std::fs::File>,
    output: &Option<String>,
    job: &Path,
    name: &str,
) -> Result<Option<Attempt>, String> {
    let (program, rest) = argv.split_first().ok_or("the judge plan has an empty compile command")?;
    let (stdout, stderr) = if trace {
        let log = match log_file.as_ref() {
            Some(file) => file,
            None => {
                let file = std::fs::File::create(job.join("compile.log")).map_err(|error| error.to_string())?;
                log_file.insert(file)
            }
        };
        let out = match output {
            Some(path) => Stdio::from(std::fs::File::create(path).map_err(|error| format!("cannot write {path}: {error}"))?),
            None => Stdio::from(log.try_clone().map_err(|error| error.to_string())?),
        };
        let err = Stdio::from(log.try_clone().map_err(|error| error.to_string())?);
        (out, err)
    } else {
        let out = match output {
            Some(path) => Stdio::from(std::fs::File::create(path).map_err(|error| format!("cannot write {path}: {error}"))?),
            None => Stdio::null(),
        };
        (out, Stdio::null())
    };
    let mut child = Command::new(program);
    crate::compiler_tmp::private_tmp(&mut child, cwd);
    crate::compiler_group::own_group(&mut child);
    let mut child = child
        .args(rest)
        .current_dir(cwd)
        .stdin(Stdio::null())
        .stdout(stdout)
        .stderr(stderr)
        .spawn()
        .map_err(|error| format!("cannot start the compiler {program}: {error}"))?;
    let Some(status) = wait_child(&mut child, deadline, stopped)? else {
        why_failed(
            job,
            &format!(
                "{} after {} ms",
                if stopped.load(Ordering::Relaxed) { "stopped" } else { "timed out" },
                started.elapsed().as_millis()
            ),
        );
        return Ok(Some(Attempt::Failed { retry: false }));
    };
    if !status.success() {
        why_failed(job, &format!("{status} as {name}"));
        return Ok(Some(Attempt::Failed { retry: true }));
    }
    Ok(None)
}

/// Spawn `cc1 -o -` piped directly into `as` (stdin), skipping intermediate `func.s` disk I/O and overlapping codegen with assembly.
#[allow(clippy::too_many_arguments)]
fn run_piped_cc1_as(
    cc1_argv: &[String],
    as_argv: &[String],
    cwd: &Path,
    deadline: Instant,
    started: Instant,
    stopped: &AtomicBool,
    trace: bool,
    log_file: &mut Option<std::fs::File>,
    job: &Path,
    name: &str,
) -> Result<Option<Attempt>, String> {
    let (cc1_prog, cc1_rest) = cc1_argv.split_first().ok_or("empty cc1 command")?;
    let (as_prog, as_rest) = as_argv.split_first().ok_or("empty as command")?;
    let (cc1_err, as_out, as_err) = if trace {
        let log = match log_file.as_ref() {
            Some(file) => file,
            None => {
                let file = std::fs::File::create(job.join("compile.log")).map_err(|error| error.to_string())?;
                log_file.insert(file)
            }
        };
        (
            Stdio::from(log.try_clone().map_err(|e| e.to_string())?),
            Stdio::from(log.try_clone().map_err(|e| e.to_string())?),
            Stdio::from(log.try_clone().map_err(|e| e.to_string())?),
        )
    } else {
        (Stdio::null(), Stdio::null(), Stdio::null())
    };
    let mut cc1_child = Command::new(cc1_prog);
    crate::compiler_tmp::private_tmp(&mut cc1_child, cwd);
    crate::compiler_group::own_group(&mut cc1_child);
    let mut cc1_child = cc1_child
        .args(cc1_rest)
        .current_dir(cwd)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(cc1_err)
        .spawn()
        .map_err(|error| format!("cannot start the compiler {cc1_prog}: {error}"))?;
    let cc1_stdout = cc1_child.stdout.take().ok_or("cc1 stdout pipe missing")?;
    let mut as_command = Command::new(as_prog);
    crate::compiler_tmp::private_tmp(&mut as_command, cwd);
    crate::compiler_group::own_group(&mut as_command);
    let mut as_child = match as_command
        .args(as_rest)
        .current_dir(cwd)
        .stdin(Stdio::from(cc1_stdout))
        .stdout(as_out)
        .stderr(as_err)
        .spawn()
    {
        Ok(child) => child,
        Err(error) => {
            crate::compiler_group::stop(&mut cc1_child);
            return Err(format!("cannot start the compiler {as_prog}: {error}"));
        }
    };
    let Some(cc1_status) = wait_child(&mut cc1_child, deadline, stopped)? else {
        crate::compiler_group::stop(&mut as_child);
        why_failed(
            job,
            &format!(
                "cc1 {} after {} ms",
                if stopped.load(Ordering::Relaxed) { "stopped" } else { "timed out" },
                started.elapsed().as_millis()
            ),
        );
        return Ok(Some(Attempt::Failed { retry: false }));
    };
    let Some(as_status) = wait_child(&mut as_child, deadline, stopped)? else {
        why_failed(
            job,
            &format!(
                "as {} after {} ms",
                if stopped.load(Ordering::Relaxed) { "stopped" } else { "timed out" },
                started.elapsed().as_millis()
            ),
        );
        return Ok(Some(Attempt::Failed { retry: false }));
    };
    if !cc1_status.success() {
        why_failed(job, &format!("cc1 {cc1_status} as {name}"));
        return Ok(Some(Attempt::Failed { retry: true }));
    }
    if !as_status.success() {
        why_failed(job, &format!("as {as_status} as {name}"));
        return Ok(Some(Attempt::Failed { retry: true }));
    }
    Ok(None)
}

/// Fast-path compile for 3-step `direct_steps` (`[cpp/cccp, cc1, as]`):
/// - Skips `cpp` using a per-turn pre-preprocessed `prelude.i` when `source` is macro/directive-free.
/// - Pipes `cc1 -o -` directly into `as` (stdin) to skip `func.s` disk I/O.
/// Both optimizations self-verify byte-for-byte against the reference `cpp -> cc1 -> func.s -> as` object on the
/// first compiling candidate per `Shared`, falling back cleanly if a toolchain disagrees.
#[allow(clippy::too_many_arguments)]
fn compile_direct_gcc(
    plan: &Plan,
    source: &str,
    job: &Path,
    stopped: &AtomicBool,
    name: &str,
    written: &Path,
    cache: &CompileCache,
) -> Result<Attempt, String> {
    let trace = std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some();
    let mut log_file: Option<std::fs::File> = None;
    let started = Instant::now();
    let deadline = started + plan.timeout;
    let steps = plan.compile_steps(job, name);
    let func_s = format!("{}/func.s", job.to_string_lossy());
    let func_i = job.join("func.i");
    let func_o = job.join("func.o");

    let piped_pair = if env_flag_default_on("DECOMP_RUST_PIPE_CC1_AS") {
        build_piped_cc1_as(&steps[1], &steps[2], &func_s)
    } else {
        None
    };

    let skip_cpp_state = if env_flag_default_on("DECOMP_RUST_SKIP_CPP") {
        let pre_opt = cache.prelude.get_or_init(|| prepare_direct_prelude(plan, deadline, stopped));
        pre_opt.as_ref().and_then(|pre| {
            if pre.verified.load(Ordering::Acquire) == 2 {
                None
            } else {
                strip_comments_if_cpp_free(source, &pre.macros).map(|stripped| (pre, stripped))
            }
        })
    } else {
        None
    };

    let skip_state = skip_cpp_state.as_ref().map(|(pre, _)| pre.verified.load(Ordering::Acquire));
    let pipe_state = cache.pipe_cc1_as.load(Ordering::Acquire);
    let need_verify_skip = skip_state == Some(0);
    let need_verify_pipe = piped_pair.is_some() && pipe_state == 0;

    if !need_verify_skip && !need_verify_pipe {
        let _ = std::fs::remove_file(&func_o);
        if let (Some((pre, stripped)), Some(1)) = (&skip_cpp_state, skip_state) {
            std::fs::write(&func_i, pre.build_input(stripped, written))
                .map_err(|error| format!("cannot write func.i: {error}"))?;
        } else {
            let _ = std::fs::remove_file(&func_i);
            std::fs::write(written, plan.candidate_file(source, name)?)
                .map_err(|error| format!("cannot write the candidate: {error}"))?;
            if let Some(failed) = run_single_step(&steps[0], job, deadline, started, stopped, trace, &mut log_file, &None, job, name)? {
                return Ok(failed);
            }
        }
        if let (Some((cc1_piped, as_piped)), 1) = (&piped_pair, pipe_state) {
            if let Some(failed) = run_piped_cc1_as(cc1_piped, as_piped, job, deadline, started, stopped, trace, &mut log_file, job, name)? {
                return Ok(failed);
            }
        } else {
            let _ = std::fs::remove_file(job.join("func.s"));
            if let Some(failed) = run_single_step(&steps[1], job, deadline, started, stopped, trace, &mut log_file, &None, job, name)? {
                return Ok(failed);
            }
            if let Some(failed) = run_single_step(&steps[2], job, deadline, started, stopped, trace, &mut log_file, &None, job, name)? {
                return Ok(failed);
            }
        }
        if !func_o.exists() {
            why_failed(job, &format!("no object as {name}"));
            return Ok(Attempt::Failed { retry: true });
        }
        return std::fs::read(&func_o)
            .map(|bytes| Attempt::Object { bytes, asm_hash: None })
            .map_err(|error| format!("cannot read the object: {error}"));
    }

    // One-time self-verification: run the 100% reference `cpp -> cc1 -> func.s -> as` path first.
    let _ = std::fs::remove_file(&func_o);
    let _ = std::fs::remove_file(&func_i);
    let _ = std::fs::remove_file(job.join("func.s"));
    std::fs::write(written, plan.candidate_file(source, name)?)
        .map_err(|error| format!("cannot write the candidate: {error}"))?;
    for step in &steps {
        if let Some(failed) = run_single_step(step, job, deadline, started, stopped, trace, &mut log_file, &None, job, name)? {
            return Ok(failed);
        }
    }
    if !func_o.exists() {
        why_failed(job, &format!("no object as {name}"));
        return Ok(Attempt::Failed { retry: true });
    }
    let ref_obj = std::fs::read(&func_o).map_err(|error| format!("cannot read the object: {error}"))?;

    // Self-verify `cc1 | as` against `ref_obj` using the `func.i` already on disk.
    if need_verify_pipe {
        if let Some((cc1_piped, as_piped)) = &piped_pair {
            let _ = std::fs::remove_file(&func_o);
            let _ = std::fs::remove_file(job.join("func.s"));
            let ok = run_piped_cc1_as(cc1_piped, as_piped, job, deadline, started, stopped, false, &mut None, job, name)
                .ok()
                .flatten()
                .is_none()
                && std::fs::read(&func_o).ok().as_deref() == Some(ref_obj.as_slice());
            if ok {
                let _ = cache.pipe_cc1_as.compare_exchange(0, 1, Ordering::Release, Ordering::Relaxed);
            } else {
                cache.pipe_cc1_as.store(2, Ordering::Release);
            }
        }
    }

    // Self-verify skip-`cpp` (`prelude.i + stripped_source`) against `ref_obj` via disk `cc1 -> func.s -> as`.
    if need_verify_skip {
        if let Some((pre, stripped)) = &skip_cpp_state {
            let _ = std::fs::remove_file(&func_o);
            let _ = std::fs::remove_file(&func_i);
            let _ = std::fs::remove_file(job.join("func.s"));
            let ok = std::fs::write(&func_i, pre.build_input(stripped, written)).is_ok()
                && run_single_step(&steps[1], job, deadline, started, stopped, false, &mut None, &None, job, name)
                    .ok()
                    .flatten()
                    .is_none()
                && run_single_step(&steps[2], job, deadline, started, stopped, false, &mut None, &None, job, name)
                    .ok()
                    .flatten()
                    .is_none()
                && std::fs::read(&func_o).ok().as_deref() == Some(ref_obj.as_slice());
            if ok {
                let _ = pre.verified.compare_exchange(0, 1, Ordering::Release, Ordering::Relaxed);
            } else {
                pre.verified.store(2, Ordering::Release);
            }
        }
    }

    Ok(Attempt::Object { bytes: ref_obj, asm_hash: None })
}

/// Compile a concatenated batch of pre-stripped, uniquely renamed candidates (`__decomp_cand_0..K-1`)
/// using the already-verified `PreprocessedPrelude`, producing a single `func.o` ELF object.
fn compile_batch_preprocessed(
    plan: &Plan,
    pre: &PreprocessedPrelude,
    combined_stripped: &str,
    job: &Path,
    stopped: &AtomicBool,
    cache: &CompileCache,
) -> Result<Attempt, String> {
    if !job.is_dir() {
        std::fs::create_dir_all(job).map_err(|error| format!("cannot make {}: {error}", job.display()))?;
    }
    let name = &plan.source_name;
    let written = plan.candidate_path(job, name);
    let func_o = job.join("func.o");
    let _ = std::fs::remove_file(&func_o);
    let trace = std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some();
    let mut log_file: Option<std::fs::File> = None;
    let started = Instant::now();
    let deadline = started + plan.timeout;

    if is_direct_gcc_3step(plan, name) {
        let steps = plan.compile_steps(job, name);
        let func_s = format!("{}/func.s", job.to_string_lossy());
        let func_i = job.join("func.i");
        std::fs::write(&func_i, pre.build_input(combined_stripped, &written))
            .map_err(|error| format!("cannot write func.i: {error}"))?;
        let piped_pair = if env_flag_default_on("DECOMP_RUST_PIPE_CC1_AS") && cache.pipe_cc1_as.load(Ordering::Acquire) == 1 {
            build_piped_cc1_as(&steps[1], &steps[2], &func_s)
        } else {
            None
        };
        if let Some((cc1_piped, as_piped)) = &piped_pair {
            if let Some(failed) = run_piped_cc1_as(cc1_piped, as_piped, job, deadline, started, stopped, trace, &mut log_file, job, name)? {
                return Ok(failed);
            }
        } else {
            let _ = std::fs::remove_file(job.join("func.s"));
            if let Some(failed) = run_single_step(&steps[1], job, deadline, started, stopped, trace, &mut log_file, &None, job, name)? {
                return Ok(failed);
            }
            if let Some(failed) = run_single_step(&steps[2], job, deadline, started, stopped, trace, &mut log_file, &None, job, name)? {
                return Ok(failed);
            }
        }
    } else if is_sn64_c_plan(plan) {
        let argv = plan.command_for(job, name);
        let (_, rest) = argv.split_first().ok_or("the judge plan has an empty compile command")?;
        let log = std::fs::File::create(job.join("compile.log")).map_err(|error| error.to_string())?;
        let i_bytes = pre.build_input(combined_stripped, &written);
        match crate::sn64::run_in_process_with_i(&rest[1..], job, deadline, stopped, &log, Some(&i_bytes)) {
            crate::sn64::InProcessOutcome::Ok { .. } => {}
            crate::sn64::InProcessOutcome::AsmDedupHit => {}
            crate::sn64::InProcessOutcome::Failed { retry, message } => {
                why_failed(job, &format!("in-process sn64 batch ({message})"));
                return Ok(Attempt::Failed { retry });
            }
        }
    } else {
        return Err("plan is not batch-compilable".into());
    }

    if !func_o.exists() {
        why_failed(job, "no object from batch compile");
        return Ok(Attempt::Failed { retry: true });
    }
    std::fs::read(&func_o)
        .map(|bytes| Attempt::Object { bytes, asm_hash: None })
        .map_err(|error| format!("cannot read the object: {error}"))
}

/// Compile a concatenated batch of uniquely renamed candidates (`__decomp_cand_0..K-1`) for IDO (`ido-5.3` / `ido-7.1`)
/// as a single `func.c` (`plan.prelude + #include "context.h" + #line 1 "func.c"` + candidates), producing one `func.o`.
fn compile_batch_ido(
    plan: &Plan,
    combined_stripped: &str,
    job: &Path,
    stopped: &AtomicBool,
) -> Result<Attempt, String> {
    if !job.is_dir() {
        std::fs::create_dir_all(job).map_err(|error| format!("cannot make {}: {error}", job.display()))?;
    }
    let name = &plan.source_name;
    let written = plan.candidate_path(job, name);
    let func_o = job.join("func.o");
    let _ = std::fs::remove_file(&func_o);
    std::fs::write(&written, plan.file_as(combined_stripped, name))
        .map_err(|error| format!("cannot write the batch candidate: {error}"))?;
    let trace = std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some();
    let mut log_file: Option<std::fs::File> = None;
    let started = Instant::now();
    let deadline = started + plan.timeout;
    for argv in plan.compile_steps(job, name) {
        if let Some(failed) = run_single_step(&argv, job, deadline, started, stopped, trace, &mut log_file, &None, job, name)? {
            return Ok(failed);
        }
    }
    if !func_o.exists() {
        why_failed(job, "no object from IDO batch compile");
        return Ok(Attempt::Failed { retry: true });
    }
    std::fs::read(&func_o)
        .map(|bytes| Attempt::Object { bytes, asm_hash: None })
        .map_err(|error| format!("cannot read the object: {error}"))
}

#[allow(clippy::too_many_arguments)]
fn compile_written(
    plan: &Plan,
    source: &str,
    job: &Path,
    stopped: &AtomicBool,
    name: &str,
    written: &Path,
    cache: Option<&CompileCache>,
    asm_cache: Option<&AsmCache>,
) -> Result<Attempt, String> {
    if let Some(cache) = cache {
        if is_direct_gcc_3step(plan, name) {
            return compile_direct_gcc(plan, source, job, stopped, name, written, cache);
        }
    }
    std::fs::write(written, plan.candidate_file(source, name)?).map_err(|error| format!("cannot write the candidate: {error}"))?;
    let _ = std::fs::remove_file(job.join("func.o"));
    if !plan.direct_steps.is_empty() && plan.objdiff.is_none() {
        let _ = std::fs::remove_file(job.join("func.i"));
        let _ = std::fs::remove_file(job.join("func.s"));
    }
    let trace = std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some();
    let mut log_file: Option<std::fs::File> = None;
    let started = Instant::now();
    let deadline = started + plan.timeout;
    let outputs = plan.step_outputs(job, name);
    let cwd = plan.objdiff.as_ref().map(|objdiff| objdiff.compile_cwd()).unwrap_or(job);
    let mut sn64_asm_hash: Option<[u8; 32]> = None;
    for (step, argv) in plan.compile_steps(job, name).into_iter().enumerate() {
        let (program, rest) = argv.split_first().ok_or("the judge plan has an empty compile command")?;
        let output = outputs.get(step).cloned().flatten();
        if is_in_process_sn64(plan, program, rest, &output) {
            let log = match log_file.as_ref() {
                Some(file) => file,
                None => {
                    let file = std::fs::File::create(job.join("compile.log")).map_err(|error| error.to_string())?;
                    log_file.insert(file)
                }
            };
            let sn64_skip = if name == plan.source_name && env_flag_default_on("DECOMP_RUST_SKIP_CPP") {
                cache.and_then(|c| {
                    let pre_opt = c.prelude.get_or_init(|| {
                        let prelude_src = format!("{}#include \"context.h\"\n#line 1 \"{}\"\n", plan.prelude, plan.source_name);
                        crate::sn64::prepare_prelude(&rest[1..], &prelude_src, cwd, &plan.stage.join("prelude_probe"), deadline, stopped)
                    });
                    pre_opt.as_ref().and_then(|pre| {
                        let state = pre.verified.load(Ordering::Acquire);
                        if state == 2 {
                            None
                        } else {
                            strip_comments_if_cpp_free(source, &pre.macros).map(|stripped| (pre, state, stripped))
                        }
                    })
                })
            } else {
                None
            };
            let use_asm_dedup = name == plan.source_name
                && env_flag_default_on("DECOMP_RUST_ASM_DEDUP")
                && asm_cache.is_some()
                && !matches!(sn64_skip, Some((_, 0, _)));
            let hit_slot: Mutex<Option<Linked>> = Mutex::new(None);
            let dedup_check = |hash: [u8; 32]| -> bool {
                if let Some(cache) = asm_cache {
                    if let Some(linked) = cache.lock().unwrap().get(&hash).cloned() {
                        *hit_slot.lock().unwrap() = Some(linked);
                        return true;
                    }
                }
                false
            };
            let dedup_opt: Option<&dyn Fn([u8; 32]) -> bool> = if use_asm_dedup { Some(&dedup_check) } else { None };
            if let Some((pre, 1, stripped)) = sn64_skip {
                let i_bytes = pre.build_input(&stripped, written);
                match crate::sn64::run_in_process_with_opts(&rest[1..], cwd, deadline, stopped, log, Some(&i_bytes), dedup_opt) {
                    crate::sn64::InProcessOutcome::Ok { asm_hash } => {
                        sn64_asm_hash = asm_hash;
                        continue;
                    }
                    crate::sn64::InProcessOutcome::AsmDedupHit => {
                        if let Some(linked) = hit_slot.lock().unwrap().take() {
                            return Ok(Attempt::AsmDedupHit(linked));
                        }
                        continue;
                    }
                    crate::sn64::InProcessOutcome::Failed { retry, message } => {
                        why_failed(job, &format!("in-process sn64 skip-cpp ({message}) as {name}"));
                        return Ok(Attempt::Failed { retry });
                    }
                }
            }
            match crate::sn64::run_in_process_with_opts(&rest[1..], cwd, deadline, stopped, log, None, dedup_opt) {
                crate::sn64::InProcessOutcome::Ok { asm_hash } => {
                    sn64_asm_hash = asm_hash;
                    // One-time byte-for-byte self-verification of SN64 skip-cpp on the first compiling candidate.
                    if let Some((pre, 0, stripped)) = sn64_skip {
                        let obj_path = job.join("func.o");
                        if let Ok(ref_obj) = std::fs::read(&obj_path) {
                            let _ = std::fs::remove_file(&obj_path);
                            let i_bytes = pre.build_input(&stripped, written);
                            let ok = matches!(
                                crate::sn64::run_in_process_with_i(&rest[1..], cwd, deadline, stopped, log, Some(&i_bytes)),
                                crate::sn64::InProcessOutcome::Ok { .. }
                            ) && std::fs::read(&obj_path).ok().as_deref() == Some(ref_obj.as_slice());
                            if ok {
                                let _ = pre.verified.compare_exchange(0, 1, Ordering::Release, Ordering::Relaxed);
                            } else {
                                pre.verified.store(2, Ordering::Release);
                                let _ = std::fs::write(&obj_path, &ref_obj);
                            }
                        }
                    }
                    continue;
                }
                crate::sn64::InProcessOutcome::AsmDedupHit => {
                    if let Some(linked) = hit_slot.lock().unwrap().take() {
                        return Ok(Attempt::AsmDedupHit(linked));
                    }
                    continue;
                }
                crate::sn64::InProcessOutcome::Failed { retry, message } => {
                    why_failed(job, &format!("in-process sn64 ({message}) as {name}"));
                    return Ok(Attempt::Failed { retry });
                }
            }
        }
        if let Some(failed) = run_single_step(&argv, cwd, deadline, started, stopped, trace, &mut log_file, &output, job, name)? {
            return Ok(failed);
        }
        if let (Some(path), Some(objdiff)) = (&output, &plan.objdiff) {
            if objdiff.asm_processor {
                let text = std::fs::read(path).map_err(|error| format!("cannot read {path}: {error}"))?;
                let fixed = crate::deep_objdiff::as_the_trees(&text, &written.to_string_lossy(), &objdiff.source_token);
                std::fs::write(path, fixed).map_err(|error| format!("cannot write {path}: {error}"))?;
            }
        }
    }
    let object = job.join("func.o");
    if !object.exists() {
        why_failed(job, &format!("no object as {name}"));
        return Ok(Attempt::Failed { retry: true });
    }
    std::fs::read(&object)
        .map(|bytes| Attempt::Object { bytes, asm_hash: sn64_asm_hash })
        .map_err(|error| format!("cannot read the object: {error}"))
}

// ---- the judge ---------------------------------------------------------------------------------------------------------------

/// What the native link-and-score step says about an object: Err means "decline, Python judges this one".
pub type Linker = Box<dyn Fn(&[u8]) -> Result<Linked, String> + Send + Sync>;
/// Multi-symbol link-and-score for a batch-compiled MIPS ELF object (one result per requested symbol name).
pub type BatchLinker = Box<dyn Fn(&[u8], &[&str]) -> Vec<Result<Linked, String>> + Send + Sync>;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Linked {
    pub exact: bool,
    pub score: i64,
    /// What the linked function is, for telling whether two candidates came out the same: `rs1:` and the SHA-256 of the linked code
    /// and its relocations (app/deep_records.py says how this differs from the app's own fingerprint of the unlinked object).
    pub output: String,
    /// The judge's difference rows of the candidate (`[marker, target, candidate]`), for the search to rank by; empty when not computed.
    pub rows: Vec<[String; 3]>,
    /// The link's problems (`\`name\` is not a known symbol...`, the same sentences the app's ROM link writes), for the compiler
    /// preflight's relocation and helper-call checks; empty when it linked cleanly.
    pub problems: Vec<String>,
}

/// The native path's own answer for one candidate.
#[derive(Clone, Debug, PartialEq, Eq)]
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
    pub native_improved: AtomicU64,
    pub delegated: AtomicU64,
    pub authoritative: AtomicU64,
    pub mismatches: AtomicU64,
    pub rejected: AtomicU64,
    pub failed: AtomicU64,
    pub batch_compiles: AtomicU64,
    pub batch_candidates: AtomicU64,
    pub batch_splits: AtomicU64,
    pub asm_dedup_hits: AtomicU64,
}

pub struct Shared {
    plan: Plan,
    link: Linker,
    /// Optional score-only linker (MIPS ROM) that skips `detailed_bytes` diff row string formatting when rows are unused.
    score_link: Option<Linker>,
    batch_link: Option<BatchLinker>,
    /// The app's own judge: judges every candidate that could be kept, and everything the native path declines.
    recorder: Arc<dyn Judge>,
    best: AtomicI64,
    stopped: AtomicBool,
    reported: AtomicBool,
    jobs: AtomicU64,
    /// Pool of reusable compile slot directories (`stage/slots/0`, `stage/slots/1`, ...) so candidates overwrite in place instead of
    /// calling `create_dir_all` + `remove_dir_all` on every compile; the caller removes `stage` at turn end.
    slots: Mutex<Vec<PathBuf>>,
    /// Per-turn compile fast-path cache (pre-preprocessed `prelude.i` + `cpp -dM` macros, `cc1 | as` and batch verification state).
    compile_cache: CompileCache,
    /// Bounded in-turn cache of deterministic native verdicts keyed by `fnv(canonical_source)` (verified by exact source string).
    source_cache: Mutex<Bounded<u64, (String, CachedNative)>>,
    /// Bounded in-turn cache of non-exact solo SN64 `Linked` results keyed by SHA-256 of normalized `.sn.s` assembly text.
    asm_cache: AsmCache,
    pub counters: Counters,
    records: Mutex<Records>,
    /// Where the records are written when this process writes them (`write_records_natively`): none, and the app's judge does.
    native_records: Arc<Mutex<Option<NativeRecords>>>,
    /// Background flusher for `native_records` so judge worker threads never block on SequenceMatcher diffs or SQLite `flock`.
    record_flusher: Mutex<Option<std::sync::mpsc::SyncSender<FlushJob>>>,
    /// When set, non-matching improvements (`0 < score < best`) are committed directly in SQLite instead of waking Python.
    native_improvements: Mutex<Option<NativeImprovements>>,
    /// Symbol names extracted from `plan.project_inputs["names"]` for MIPS C++ unmangling, so `plan.project_inputs`
    /// (which also holds the full symbol-address map and segments as `serde_json::Value`) can be dropped after `rom_linker`.
    unmangle_names: Option<HashSet<String>>,
    /// The difference rows of the candidates judged natively, by the candidate's id (the search takes them with the verdict).
    rows: Mutex<HashMap<u64, Vec<[String; 3]>>>,
    /// What the candidates judged natively linked to (`Linked::output`), by the candidate's id, for the engine's output feedback.
    outputs: Mutex<HashMap<u64, String>>,
}

struct NativeRecords {
    connection: rusqlite::Connection,
    function_id: i64,
    scope: String,
}

enum FlushJob {
    Batch { items: Vec<Value>, bases: serde_json::Map<String, Value> },
    Sync(std::sync::mpsc::Sender<()>),
}

struct NativeImprovements {
    agent_id: Option<i64>,
    context_version: Option<i64>,
    on_improved: Option<Arc<dyn Fn(i64, &str) + Send + Sync>>,
}

/// What the app's records of a search need from the candidates judged here (see `record`): kept in memory, sent in batches.
struct Records {
    on: bool,
    /// The source every candidate is measured against (the function's saved best, which moves when the app keeps an improvement).
    base: String,
    /// The texts of the bases the pending items refer to, by SHA-256.
    bases: HashMap<String, String>,
    /// The fingerprint of what a source linked to, for the sources judged here: a candidate's `prior` is its base's.
    outputs: HashMap<String, String>,
    pending: Vec<Value>,
    since: Instant,
}

const RECORD_BATCH: usize = 256;
const RECORD_EVERY: Duration = Duration::from_secs(1);
const OUTPUTS_KEPT: usize = 20_000;
const MAX_PENDING_ROWS: usize = 256;
const MAX_PENDING_OUTPUTS: usize = 256;
const MAX_SOURCE_CACHE: usize = 512;
const MAX_ASM_CACHE: usize = 1024;
/// What each of a turn's two caches may hold: a result keeps one difference row per instruction, so a count alone let a
/// 7,700-instruction function's caches grow to gigabytes.
const MAX_CACHE_BYTES: usize = 128 * 1024 * 1024;

/// A map cleared when the next entry would pass `max_entries` or `max_bytes` (the sizes are the caller's estimates).
struct Bounded<K, V> {
    map: HashMap<K, (V, usize)>,
    bytes: usize,
    max_entries: usize,
    max_bytes: usize,
}

impl<K: std::hash::Hash + Eq, V> Bounded<K, V> {
    fn new(max_entries: usize, max_bytes: usize) -> Self {
        Self { map: HashMap::new(), bytes: 0, max_entries, max_bytes }
    }

    fn get(&self, key: &K) -> Option<&V> {
        self.map.get(key).map(|(value, _)| value)
    }

    fn insert(&mut self, key: K, value: V, size: usize) {
        if let Some((_, old)) = self.map.remove(&key) {
            self.bytes -= old;
        }
        if size > self.max_bytes {
            return;
        }
        if self.map.len() >= self.max_entries || self.bytes + size > self.max_bytes {
            self.clear();
        }
        self.bytes += size;
        self.map.insert(key, (value, size));
    }

    fn clear(&mut self) {
        self.map.clear();
        self.bytes = 0;
    }

    fn shrink_to_fit(&mut self) {
        self.map.shrink_to_fit();
    }
}

type AsmCache = Mutex<Bounded<[u8; 32], Linked>>;

/// About the memory a result holds: its rows are three small heap strings each, which the allocator rounds up to 16 bytes.
fn linked_bytes(linked: &Linked) -> usize {
    let text = |text: &String| std::mem::size_of::<String>() + text.capacity().next_multiple_of(16);
    std::mem::size_of::<Linked>()
        + linked.output.capacity()
        + linked.rows.iter().flatten().map(text).sum::<usize>()
        + linked.problems.iter().map(text).sum::<usize>()
}

#[derive(Clone)]
enum CachedNative {
    Failed,
    Scored { linked: Linked, has_rows: bool },
}

struct SlotGuard<'a> {
    shared: &'a Shared,
    dir: Option<PathBuf>,
}

impl SlotGuard<'_> {
    fn path(&self) -> &Path {
        self.dir.as_deref().expect("slot guard active")
    }
}

impl Drop for SlotGuard<'_> {
    fn drop(&mut self) {
        if let Some(dir) = self.dir.take() {
            self.shared.slots.lock().unwrap().push(dir);
        }
    }
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

fn sha(text: &str) -> String {
    hex(&Sha256::digest(text.as_bytes()))
}

impl Shared {
    pub fn new(plan: Plan, link: Linker, recorder: Arc<dyn Judge>, best: Option<i64>) -> Arc<Shared> {
        Self::new_full(plan, link, None, None, recorder, best)
    }

    pub fn new_with_batch(
        plan: Plan,
        link: Linker,
        batch_link: Option<BatchLinker>,
        recorder: Arc<dyn Judge>,
        best: Option<i64>,
    ) -> Arc<Shared> {
        Self::new_full(plan, link, None, batch_link, recorder, best)
    }

    pub fn new_full(
        mut plan: Plan,
        link: Linker,
        score_link: Option<Linker>,
        batch_link: Option<BatchLinker>,
        recorder: Arc<dyn Judge>,
        best: Option<i64>,
    ) -> Arc<Shared> {
        let unmangle_names = plan.project_inputs["names"]
            .as_object()
            .map(|names| names.keys().cloned().collect::<HashSet<String>>());
        // `rom_linker` has already loaded `project_inputs` and `comparison`; drop the redundant JSON trees.
        plan.project_inputs = Value::Null;
        plan.comparison = Value::Null;
        Arc::new(Shared {
            plan,
            link,
            score_link,
            batch_link,
            recorder,
            best: AtomicI64::new(best.unwrap_or(NO_BEST)),
            stopped: AtomicBool::new(false),
            reported: AtomicBool::new(false),
            jobs: AtomicU64::new(0),
            slots: Mutex::new(Vec::new()),
            compile_cache: CompileCache::default(),
            source_cache: Mutex::new(Bounded::new(MAX_SOURCE_CACHE, MAX_CACHE_BYTES)),
            asm_cache: Mutex::new(Bounded::new(MAX_ASM_CACHE, MAX_CACHE_BYTES)),
            counters: Counters::default(),
            native_records: Arc::new(Mutex::new(None)),
            record_flusher: Mutex::new(None),
            native_improvements: Mutex::new(None),
            unmangle_names,
            rows: Mutex::new(HashMap::new()),
            outputs: Mutex::new(HashMap::new()),
            records: Mutex::new(Records { on: false, base: String::new(), bases: HashMap::new(), outputs: HashMap::new(), pending: vec![], since: Instant::now() }),
        })
    }

    /// The real link-and-score: `mips_rom::link_bytes_prepared` against the project's ROM, then `mips_diff::PreparedComparison::detailed_bytes`.
    #[allow(dead_code)]
    pub fn rom_linker(plan: &Plan) -> Result<Linker, String> {
        Self::rom_linkers(plan).map(|(linker, _)| linker)
    }

    /// Build both the single-symbol `Linker` and (for ROM-mode MIPS) the multi-symbol `BatchLinker` sharing one loaded ROM project.
    #[allow(dead_code)]
    pub fn rom_linkers(plan: &Plan) -> Result<(Linker, Option<BatchLinker>), String> {
        let (solo, _score_only, batch) = Self::rom_linkers_with_score(plan)?;
        Ok((solo, batch))
    }

    /// Build the detailed `Linker`, optional score-only `Linker` (skips `detailed_bytes` diff row string formatting when
    /// `detail=false`), and optional `BatchLinker`, all sharing one loaded ROM project and `PreparedComparison`.
    pub fn rom_linkers_with_score(plan: &Plan) -> Result<(Linker, Option<Linker>, Option<BatchLinker>), String> {
        match plan.processor.as_str() {
            "mips" => {}
            "arm" => return Ok((crate::deep_arm::linker(plan)?, None, None)),
            "objdiff" => return Ok((crate::deep_objdiff::linker(plan)?, None, None)),
            other => return Err(format!("the native judge cannot link for `{other}`")),
        }
        let project = Arc::new(rom_project::Project::load(plan.project_inputs.clone())?);
        let comparison = Arc::new(mips_diff::PreparedComparison::from_value(&plan.comparison)?.ok_or("the target cannot be compared natively")?);
        let prepared_target = Arc::new(mips_rom::PreparedTarget::from_value(&plan.target)?);
        let (offset, align) = (plan.rom_offset, plan.align_branches);

        let solo = {
            let (project, comparison, prepared_target) = (Arc::clone(&project), Arc::clone(&comparison), Arc::clone(&prepared_target));
            Box::new(move |object: &[u8]| {
                let mut reader = ProjectReader(project.view(Some(offset))?);
                let Some(linked) = block_on_ready(mips_rom::link_bytes_prepared(object, &prepared_target, &mut reader))? else {
                    return Err("the link produced no code".into());
                };
                let clean = linked.problems.is_empty();
                let output = fingerprint_linked(&linked.linked, &linked.relocs);
                let (score, rows) = comparison
                    .detailed_bytes(&linked.code, linked.relocs, align, clean)?
                    .ok_or("the comparison produced no score")?;
                Ok(Linked { exact: linked.exact, score, output, rows, problems: linked.problems })
            }) as Linker
        };

        let score_only = {
            let (project, comparison, prepared_target) = (Arc::clone(&project), Arc::clone(&comparison), Arc::clone(&prepared_target));
            Box::new(move |object: &[u8]| {
                let mut reader = ProjectReader(project.view(Some(offset))?);
                let Some(linked) = block_on_ready(mips_rom::link_bytes_prepared(object, &prepared_target, &mut reader))? else {
                    return Err("the link produced no code".into());
                };
                let clean = linked.problems.is_empty();
                let output = fingerprint_linked(&linked.linked, &linked.relocs);
                let score = comparison
                    .score_bytes(&linked.code, linked.relocs, align, clean)?
                    .ok_or("the comparison produced no score")?;
                Ok(Linked { exact: linked.exact, score, output, rows: Vec::new(), problems: linked.problems })
            }) as Linker
        };

        let batch = Box::new(move |object: &[u8], symbols: &[&str]| -> Vec<Result<Linked, String>> {
            let view = match project.view(Some(offset)) {
                Ok(view) => view,
                Err(error) => return (0..symbols.len()).map(|_| Err(error.clone())).collect(),
            };
            let mut reader = ProjectReader(view);
            let linked_vec = match block_on_ready(mips_rom::link_bytes_prepared_batch(object, &prepared_target, symbols, &mut reader)) {
                Ok(Some(vec)) => vec,
                Ok(None) => return (0..symbols.len()).map(|_| Err("the link produced no code".into())).collect(),
                Err(error) => return (0..symbols.len()).map(|_| Err(error.clone())).collect(),
            };
            linked_vec
                .into_iter()
                .map(|entry| {
                    let Some(linked) = entry else {
                        return Err("the link produced no code".into());
                    };
                    let clean = linked.problems.is_empty();
                    let output = fingerprint_linked(&linked.linked, &linked.relocs);
                    let (score, rows) = comparison
                        .detailed_bytes(&linked.code, linked.relocs, align, clean)?
                        .ok_or("the comparison produced no score")?;
                    Ok(Linked { exact: linked.exact, score, output, rows, problems: linked.problems })
                })
                .collect()
        }) as BatchLinker;

        Ok((solo, Some(score_only), Some(batch)))
    }

    pub fn best(&self) -> Option<i64> {
        Some(self.best.load(Ordering::Relaxed)).filter(|best| *best != NO_BEST)
    }

    #[cfg(test)]
    fn authoritative(&self, source: &str, native: Option<Linked>) -> Verdict {
        self.authoritative_for(source, native, "")
    }

    fn authoritative_for(&self, source: &str, native: Option<Linked>, family: &str) -> Verdict {
        self.counters.authoritative.fetch_add(1, Ordering::Relaxed);
        let before = self.best.load(Ordering::Relaxed);
        let verdict = self.recorder.judge_family(source, family);
        if let Some(score) = verdict.score {
            self.best.fetch_min(score, Ordering::Relaxed);
        }
        if verdict.score.is_some_and(|score| score < before) {
            self.new_base(source, native.as_ref().map(|native| native.output.clone()));
        }
        if let Some(native) = native {
            let said = if native.exact { 0 } else { native.score.max(1) };
            if verdict.fatal.is_none() {
                self.recorder.parity(source, said, verdict.score);
            }
            if verdict.score != Some(said) {
                self.counters.mismatches.fetch_add(1, Ordering::Relaxed);
                eprintln!("deep judge: native score {said} but the app's judge says {:?} (the app's is kept)", verdict.score);
            }
        }
        verdict
    }

    fn delegate(&self, source: &str, why: &str, family: &str) -> Verdict {
        self.counters.delegated.fetch_add(1, Ordering::Relaxed);
        if std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some() {
            eprintln!("deep judge: delegated to the app's judge: {why}");
        }
        let before = self.best.load(Ordering::Relaxed);
        let verdict = self.recorder.judge_family(source, family);
        if let Some(score) = verdict.score {
            self.best.fetch_min(score, Ordering::Relaxed);
            if score < before {
                self.new_base(source, None);
            }
        }
        verdict
    }

    // ---- the records a natively judged candidate leaves (app/deep_records.py writes them) -------------------------------

    /// Keep records: measure every candidate against `base`, the function's saved best source, whose own fingerprint is taken now.
    pub fn keep_records(&self, base: &str) {
        let output = match self.native_only_with_rows(base, false) {
            Native::Scored(linked) => Some(linked.output),
            _ => None,
        };
        let mut records = self.records.lock().unwrap();
        records.on = true;
        records.base = sha(base);
        let key = records.base.clone();
        records.bases.insert(key, base.to_string());
        if let Some(output) = output {
            let key = records.base.clone();
            records.outputs.insert(key, output);
        }
    }

    /// Write the records here, in the project's database, instead of through the app's judge process (deep_records.rs).
    pub fn write_records_natively(&self, db_path: &Path, function_id: i64, scope: &str) -> Result<(), String> {
        let connection = crate::deep_records::open(db_path)?;
        *self.native_records.lock().unwrap() = Some(NativeRecords { connection, function_id, scope: scope.to_string() });
        let (tx, rx) = std::sync::mpsc::sync_channel::<FlushJob>(4);
        let native_records = Arc::clone(&self.native_records);
        std::thread::spawn(move || {
            for job in rx {
                match job {
                    FlushJob::Batch { items, bases } => {
                        let written = match native_records.lock().unwrap().as_mut() {
                            Some(native) => match crate::deep_records::write(&mut native.connection, native.function_id, &native.scope, &items, &bases) {
                                Ok(written) => written,
                                Err(error) => {
                                    eprintln!("deep judge: the records were not written: {error}");
                                    0
                                }
                            },
                            None => 0,
                        };
                        if written < items.len() && std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some() {
                            eprintln!("deep judge: {} of {} records written", written, items.len());
                        }
                    }
                    FlushJob::Sync(done) => {
                        let _ = done.send(());
                    }
                }
            }
        });
        *self.record_flusher.lock().unwrap() = Some(tx);
        Ok(())
    }

    /// Commit non-matching improvements (`0 < score < best`) directly in SQLite (deep_records.rs) instead of waking Python.
    /// Applies only to ROM-mode MIPS/ARM plans (`objdiff` and exact matches always go to Python).
    pub fn enable_native_improvements(
        &self,
        agent_id: Option<i64>,
        context_version: Option<i64>,
        on_improved: Option<Arc<dyn Fn(i64, &str) + Send + Sync>>,
    ) {
        if self.plan.objdiff.is_some() || !matches!(self.plan.processor.as_str(), "mips" | "arm") {
            return;
        }
        let version = context_version.or(self.plan.context_version);
        *self.native_improvements.lock().unwrap() = Some(NativeImprovements { agent_id, context_version: version, on_improved });
    }

    /// Attempt to commit a non-matching improvement (`0 < score < best`) natively in Rust.
    /// Returns `Some(verdict)` if handled natively (improved, stale, or function no longer open), or `None` to fall back to Python.
    fn commit_native_improvement(
        &self,
        source: &str,
        linked: &Linked,
        score: i64,
        family: &str,
        baseline: i64,
        started: Instant,
    ) -> Option<Verdict> {
        if !linked.problems.is_empty() {
            return None;
        }
        let (agent_id, context_version, on_improved) = {
            let guard = self.native_improvements.lock().unwrap();
            let config = guard.as_ref()?;
            (config.agent_id, config.context_version, config.on_improved.clone())
        };
        let renamed;
        let canonical = if mentions_alias(source, &self.plan.aliases) {
            let name = self.plan.target["name"].as_str()?;
            renamed = rename_aliases(source, &self.plan.aliases, name);
            renamed.as_str()
        } else {
            source
        };
        // Snapshot the current base and prior output before updating `records.base`, so the trial record measures against the old best.
        let trial_payload: Option<(Value, serde_json::Map<String, Value>)> = if !family.is_empty() {
            let records = self.records.lock().unwrap();
            if records.on {
                let base = records.base.clone();
                let prior = records.outputs.get(&base).cloned();
                let mut bases = serde_json::Map::new();
                if let Some(text) = records.bases.get(&base) {
                    bases.insert(base.clone(), Value::String(text.clone()));
                }
                let item = json!({
                    "source": canonical,
                    "family": family,
                    "base": base,
                    "score": score,
                    "baseline": baseline.min(1_000_000_000),
                    "output": linked.output,
                    "prior": prior,
                    "elapsed_ms": started.elapsed().as_millis() as u64,
                });
                Some((item, bases))
            } else {
                None
            }
        } else {
            None
        };
        let outcome = {
            let mut guard = self.native_records.lock().unwrap();
            let native = guard.as_mut()?;
            let scope = native.scope.clone();
            let function_id = native.function_id;
            let trial = trial_payload.as_ref().map(|(item, bases)| (scope.as_str(), item, bases));
            let imp = crate::deep_records::Improvement {
                function_id,
                agent_id,
                score,
                source: canonical,
                context_version,
                trial,
            };
            crate::deep_records::commit_improvement(&mut native.connection, &imp)
        };
        match outcome {
            Ok(crate::deep_records::CommitOutcome::Improved { .. }) => {
                self.counters.native_improved.fetch_add(1, Ordering::Relaxed);
                self.best.fetch_min(score, Ordering::Relaxed);
                self.new_base(canonical, Some(linked.output.clone()));
                if let Some(callback) = on_improved {
                    callback(score, family);
                }
                Some(Verdict { score: Some(score), matched: false, fatal: None })
            }
            Ok(crate::deep_records::CommitOutcome::Stale { current_best, .. }) => {
                if let Some(current) = current_best {
                    self.best.fetch_min(current, Ordering::Relaxed);
                }
                Some(Verdict { score: Some(score), matched: false, fatal: None })
            }
            Ok(crate::deep_records::CommitOutcome::NotOpen { status }) => {
                let name = self.plan.target["name"].as_str().unwrap_or("function");
                Some(Verdict { score: None, matched: false, fatal: Some(format!("{name} is {status}, not open any more")) })
            }
            Ok(crate::deep_records::CommitOutcome::Reported) => None,
            Err(error) => {
                eprintln!("deep judge: native improvement commit failed, delegating to app judge: {error}");
                None
            }
        }
    }

    /// The app kept `source` as the function's best: later candidates are measured against it.
    fn new_base(&self, source: &str, output: Option<String>) {
        if !self.records.lock().unwrap().on {
            return;
        }
        let output = output.or_else(|| match self.native_only_with_rows(source, false) {
            Native::Scored(linked) => Some(linked.output),
            _ => None,
        });
        let mut records = self.records.lock().unwrap();
        records.base = sha(source);
        let key = records.base.clone();
        records.bases.insert(key, source.to_string());
        if let Some(output) = output {
            let key = records.base.clone();
            records.outputs.insert(key, output);
        }
    }

    /// One natively judged candidate's record: the score (None: it did not compile), the best at the time, what it linked to.
    fn record(&self, source: &str, family: &str, score: Option<i64>, baseline: i64, output: Option<String>, started: Instant) {
        if family.is_empty() {
            return;
        }
        {
            let mut records = self.records.lock().unwrap();
            if !records.on {
                return;
            }
            let digest = sha(source);
            let prior = records.outputs.get(&records.base).cloned();
            if let Some(output) = &output {
                if records.outputs.len() >= OUTPUTS_KEPT {
                    let base = records.base.clone();
                    let kept = records.outputs.get(&base).cloned();
                    records.outputs.clear();
                    if let Some(kept) = kept {
                        records.outputs.insert(base, kept);
                    }
                }
                records.outputs.insert(digest, output.clone());
            }
            let item = json!({"source": source, "family": family, "base": records.base, "score": score,
                              "baseline": baseline.min(1_000_000_000), "output": output, "prior": prior,
                              "elapsed_ms": started.elapsed().as_millis() as u64});
            records.pending.push(item);
        }
        self.flush_records(false);
    }

    /// Send the pending records to the app's judge process: when a batch has built up or a second has passed, or whenever `force`.
    pub fn flush_records(&self, force: bool) {
        let taken = {
            let mut records = self.records.lock().unwrap();
            if records.pending.is_empty() || (!force && records.pending.len() < RECORD_BATCH && records.since.elapsed() < RECORD_EVERY) {
                None
            } else {
                records.since = Instant::now();
                let items = std::mem::take(&mut records.pending);
                let wanted: Vec<String> = items.iter().filter_map(|item| item["base"].as_str().map(str::to_string)).collect();
                let bases: serde_json::Map<String, Value> =
                    wanted.iter().filter_map(|key| records.bases.get(key).map(|text| (key.clone(), Value::String(text.clone())))).collect();
                // Evict superseded base sources now that every pending item referencing them has been taken.
                let current = records.base.clone();
                records.bases.retain(|key, _| key == &current);
                Some((items, bases))
            }
        };
        if let Some(tx) = self.record_flusher.lock().unwrap().clone() {
            if let Some((items, bases)) = taken {
                if force {
                    let _ = tx.send(FlushJob::Batch { items, bases });
                } else if let Err(std::sync::mpsc::TrySendError::Full(FlushJob::Batch { items, bases })) = tx.try_send(FlushJob::Batch { items, bases }) {
                    // Queue is full: fall back to blocking send so no records are dropped.
                    let _ = tx.send(FlushJob::Batch { items, bases });
                }
            }
            if force {
                let (done_tx, done_rx) = std::sync::mpsc::channel();
                if tx.send(FlushJob::Sync(done_tx)).is_ok() {
                    let _ = done_rx.recv();
                }
            }
            return;
        }
        let Some((items, bases)) = taken else { return };
        let written = match self.native_records.lock().unwrap().as_mut() {
            Some(native) => match crate::deep_records::write(&mut native.connection, native.function_id, &native.scope, &items, &bases) {
                Ok(written) => written,
                Err(error) => {
                    eprintln!("deep judge: the records were not written: {error}");
                    0
                }
            },
            None => self.recorder.records(&items, &bases),
        };
        if written < items.len() && std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some() {
            eprintln!("deep judge: {} of {} records written", written, items.len());
        }
    }

    fn checkout_slot(&self) -> Result<SlotGuard<'_>, String> {
        let dir = match self.slots.lock().unwrap().pop() {
            Some(dir) => dir,
            None => {
                let id = self.jobs.fetch_add(1, Ordering::Relaxed);
                let dir = self.plan.stage.join("slots").join(id.to_string());
                std::fs::create_dir_all(&dir).map_err(|error| format!("cannot make {}: {error}", dir.display()))?;
                dir
            }
        };
        Ok(SlotGuard { shared: self, dir: Some(dir) })
    }

    /// Whether this `Shared` plan can run multi-candidate batch compilation.
    fn batch_capable(&self) -> bool {
        self.batch_link.is_some()
            && self.plan.processor == "mips"
            && self.plan.objdiff.is_none()
            && self.plan.wrap.is_empty()
            && self.plan.target["name"].as_str().is_some_and(|name| !name.is_empty())
            && (((is_direct_gcc_3step(&self.plan, &self.plan.source_name) || is_sn64_c_plan(&self.plan))
                && env_flag_default_on("DECOMP_RUST_SKIP_CPP"))
                || is_ido_c_plan(&self.plan))
    }

    pub fn preferred_batch_size(&self) -> usize {
        if !self.batch_capable() || self.compile_cache.batch_verified.load(Ordering::Acquire) == 2 {
            return 1;
        }
        configured_batch_size()
    }

    fn cache_source_result(&self, source: &str, value: CachedNative) {
        let cache_key = crate::deep_permute::fnv(source);
        let mut cache = self.source_cache.lock().unwrap();
        if let Some((existing_src, CachedNative::Scored { has_rows: true, .. })) = cache.get(&cache_key) {
            if existing_src == source && matches!(value, CachedNative::Scored { has_rows: false, .. }) {
                return;
            }
        }
        let size = source.len()
            + match &value {
                CachedNative::Scored { linked, .. } => linked_bytes(linked),
                CachedNative::Failed => 0,
            };
        cache.insert(cache_key, (source.to_string(), value), size);
    }

    /// Compile, link and score a canonicalized, already-`check_source`-validated candidate solo.
    /// `use_cache`: when false (e.g. batch self-verification), always compiles fresh without reading `source_cache` or `asm_cache`.
    /// `want_rows`: when false, uses `score_link` (if available) to skip `detailed_bytes` diff row string formatting.
    fn native_only_canonical(&self, source: &str, use_cache: bool, want_rows: bool) -> Native {
        if use_cache {
            let cache_key = crate::deep_permute::fnv(source);
            if let Some(hit) = self.source_cache.lock().unwrap().get(&cache_key).and_then(|(s, v)| (s == source).then(|| v.clone())) {
                match hit {
                    CachedNative::Failed => return Native::Failed,
                    CachedNative::Scored { linked, has_rows } if !want_rows || has_rows => return Native::Scored(linked),
                    CachedNative::Scored { .. } => {}
                }
            }
        }
        let slot = match self.checkout_slot() {
            Ok(slot) => slot,
            Err(message) => return Native::Declined(message),
        };
        let asm_cache_opt = if use_cache && want_rows { Some(&self.asm_cache) } else { None };
        let compiled = compile_with_cache(&self.plan, source, slot.path(), &self.stopped, Some(&self.compile_cache), asm_cache_opt);
        drop(slot);
        let (object, asm_hash) = match compiled {
            Ok(Compiled::Object { bytes, asm_hash }) => (bytes, asm_hash),
            Ok(Compiled::AsmDedupHit(linked)) => {
                self.counters.asm_dedup_hits.fetch_add(1, Ordering::Relaxed);
                if use_cache {
                    self.cache_source_result(source, CachedNative::Scored { linked: linked.clone(), has_rows: true });
                }
                return Native::Scored(linked);
            }
            Ok(Compiled::Failed { deterministic }) => {
                if deterministic && use_cache {
                    self.cache_source_result(source, CachedNative::Failed);
                }
                return Native::Failed;
            }
            Err(message) => return Native::Declined(message),
        };
        // (the app's ARM link reads the object's names as they are)
        let object = if self.plan.processor == "mips" && needs_unmangle(&object) {
            match self.unmangle_names.as_ref().and_then(|names| unmangle_set(&object, names)) {
                Some(object) => object,
                None => return Native::Declined("names the app's unmangler may rewrite".into()),
            }
        } else {
            object
        };
        let (linker, has_rows): (&Linker, bool) = if !want_rows {
            match self.score_link.as_ref() {
                Some(score_link) => (score_link, false),
                None => (&self.link, true),
            }
        } else {
            (&self.link, true)
        };
        match linker(&object) {
            Ok(linked) => {
                if use_cache {
                    if has_rows {
                        if let Some(hash) = asm_hash {
                            if !linked.exact {
                                let mut asm_cache = self.asm_cache.lock().unwrap();
                                asm_cache.insert(hash, linked.clone(), linked_bytes(&linked));
                            }
                        }
                    }
                    self.cache_source_result(source, CachedNative::Scored { linked: linked.clone(), has_rows });
                }
                Native::Scored(linked)
            }
            Err(message) => Native::Declined(message),
        }
    }

    /// What the native path alone says about a candidate, with nothing sent to the app's judge.
    pub fn native_only(&self, source: &str) -> Native {
        self.native_only_with_rows(source, true)
    }

    /// Like `native_only`, but when `want_rows` is false skips formatting `Vec<[String; 3]>` diff rows on MIPS ROM plans.
    pub fn native_only_with_rows(&self, source: &str, want_rows: bool) -> Native {
        let renamed;
        let source = if mentions_alias(source, &self.plan.aliases) {
            let Some(name) = self.plan.target["name"].as_str() else {
                return Native::Declined("a name the function had before".into());
            };
            renamed = rename_aliases(source, &self.plan.aliases, name);
            renamed.as_str()
        } else {
            source
        };
        if check_source(source, self.plan.max_bytes).is_err() {
            return Native::Rejected;
        }
        self.native_only_canonical(source, true, want_rows)
    }

    pub fn judge_one(&self, source: &str) -> Verdict {
        self.judge_with(source, "")
    }

    fn finish_native(&self, source: &str, family: &str, native: Native, baseline: i64, started: Instant) -> Verdict {
        match native {
            Native::Rejected => {
                self.counters.rejected.fetch_add(1, Ordering::Relaxed);
                self.record(source, family, None, baseline, None, started);
                Verdict::default()
            }
            Native::Failed => {
                self.counters.failed.fetch_add(1, Ordering::Relaxed);
                self.record(source, family, None, baseline, None, started);
                Verdict::default()
            }
            Native::Declined(why) => self.delegate(source, &why, family),
            Native::Scored(linked) => {
                self.counters.native.fetch_add(1, Ordering::Relaxed);
                self.keep_rows(source, &linked.rows);
                self.keep_output(source, &linked.output);
                let score = if linked.exact { 0 } else { linked.score.max(1) };
                if !linked.exact && score > 0 && score < self.best.load(Ordering::Relaxed) {
                    if let Some(verdict) = self.commit_native_improvement(source, &linked, score, family, baseline, started) {
                        return verdict;
                    }
                }
                if linked.exact || score < self.best.load(Ordering::Relaxed) {
                    return self.authoritative_for(source, Some(linked), family);
                }
                self.record(source, family, Some(score), baseline, Some(linked.output), started);
                Verdict { score: Some(score), matched: false, fatal: None }
            }
        }
    }

    /// Judge a candidate the engine proposed under `family` (empty: no records are kept for it).
    pub fn judge_with(&self, source: &str, family: &str) -> Verdict {
        let started = Instant::now();
        let baseline = self.best.load(Ordering::Relaxed);
        let native = self.native_only(source);
        self.finish_native(source, family, native, baseline, started)
    }

    /// Compile and link a slice of batch-eligible candidates together, binary-splitting on compile errors
    /// and running a one-time byte-identical self-check against solo compiles on the first successful batch.
    fn eval_batch_recursive(
        &self,
        pre: Option<&PreprocessedPrelude>,
        target_name: &str,
        slice: &[(usize, String, String)],
    ) -> Vec<Native> {
        if slice.is_empty() {
            return vec![];
        }
        if slice.len() == 1 || self.compile_cache.batch_verified.load(Ordering::Acquire) == 2 {
            return slice.iter().map(|(_, canonical, _)| self.native_only_canonical(canonical, true, true)).collect();
        }
        let Some(batch_link) = self.batch_link.as_ref() else {
            return slice.iter().map(|(_, canonical, _)| self.native_only_canonical(canonical, true, true)).collect();
        };

        let mut synth_names = Vec::with_capacity(slice.len());
        let mut combined = String::new();
        for (k, (_, _, stripped)) in slice.iter().enumerate() {
            let synth = format!("{BATCH_SYNTH_PREFIX}{k}");
            let Some(renamed) = prepare_batch_candidate(stripped, target_name, &synth) else {
                // Defensive fallback if somehow ineligible.
                return slice.iter().map(|(_, canonical, _)| self.native_only_canonical(canonical, true, true)).collect();
            };
            if k > 0 {
                combined.push('\n');
            }
            combined.push_str(&renamed);
            synth_names.push(synth);
        }

        let slot = match self.checkout_slot() {
            Ok(slot) => slot,
            Err(message) => return vec![Native::Declined(message); slice.len()],
        };
        let compiled = match pre {
            Some(pre) => compile_batch_preprocessed(&self.plan, pre, &combined, slot.path(), &self.stopped, &self.compile_cache),
            None => compile_batch_ido(&self.plan, &combined, slot.path(), &self.stopped),
        };
        drop(slot);

        let object = match compiled {
            Ok(Attempt::Object { bytes, .. }) => {
                self.counters.batch_compiles.fetch_add(1, Ordering::Relaxed);
                self.counters.batch_candidates.fetch_add(slice.len() as u64, Ordering::Relaxed);
                bytes
            }
            Ok(Attempt::AsmDedupHit(linked)) => return vec![Native::Scored(linked); slice.len()],
            Ok(Attempt::Failed { retry: true }) => {
                self.counters.batch_splits.fetch_add(1, Ordering::Relaxed);
                // Binary-split error recovery so one bad candidate never poisons valid siblings.
                let mid = slice.len() / 2;
                let mut left = self.eval_batch_recursive(pre, target_name, &slice[..mid]);
                let right = self.eval_batch_recursive(pre, target_name, &slice[mid..]);
                left.extend(right);
                return left;
            }
            Ok(Attempt::Failed { retry: false }) => return vec![Native::Failed; slice.len()],
            Err(message) => return vec![Native::Declined(message); slice.len()],
        };

        let object = if self.plan.processor == "mips" && needs_unmangle(&object) {
            match self.unmangle_names.as_ref().and_then(|names| unmangle_set(&object, names)) {
                Some(object) => object,
                None => return vec![Native::Declined("names the app's unmangler may rewrite".into()); slice.len()],
            }
        } else {
            object
        };

        let synth_refs: Vec<&str> = synth_names.iter().map(String::as_str).collect();
        let linked_results = batch_link(&object, &synth_refs);

        // One-time byte-identical self-verification on the first successful batch of >= 2 candidates per `Shared`.
        if self.compile_cache.batch_verified.load(Ordering::Acquire) == 0 && linked_results.len() >= 2 {
            if let (Ok(l0), Ok(l1)) = (&linked_results[0], &linked_results[1]) {
                let solo0 = self.native_only_canonical(&slice[0].1, false, false);
                let solo1 = self.native_only_canonical(&slice[1].1, false, false);
                let ok0 = matches!(&solo0, Native::Scored(s) if s.exact == l0.exact && s.score == l0.score && s.output == l0.output);
                let ok1 = matches!(&solo1, Native::Scored(s) if s.exact == l1.exact && s.score == l1.score && s.output == l1.output);
                if ok0 && ok1 {
                    let _ = self.compile_cache.batch_verified.compare_exchange(0, 1, Ordering::Release, Ordering::Relaxed);
                } else {
                    if std::env::var_os("DECOMP_DEEP_JUDGE_TRACE").is_some() {
                        eprintln!(
                            "deep judge: batch self-verification mismatch! ok0={ok0} ok1={ok1} batch0=({},{},{}) solo0={:?} batch1=({},{},{}) solo1={:?}",
                            l0.exact, l0.score, l0.output, solo0, l1.exact, l1.score, l1.output, solo1
                        );
                    }
                    self.compile_cache.batch_verified.store(2, Ordering::Release);
                    let mut fallback = Vec::with_capacity(slice.len());
                    fallback.push(self.native_only_canonical(&slice[0].1, false, true));
                    fallback.push(self.native_only_canonical(&slice[1].1, false, true));
                    for (_, canonical, _) in &slice[2..] {
                        fallback.push(self.native_only_canonical(canonical, true, true));
                    }
                    return fallback;
                }
            }
        }

        let mut out = Vec::with_capacity(slice.len());
        for ((_, canonical, _), res) in slice.iter().zip(linked_results) {
            match res {
                Ok(linked) => {
                    self.cache_source_result(canonical, CachedNative::Scored { linked: linked.clone(), has_rows: true });
                    out.push(Native::Scored(linked));
                }
                Err(message) => out.push(Native::Declined(message)),
            }
        }
        out
    }

    /// Judge a batch of candidates, compiling eligible directive/static-free MIPS candidates together in one compiler invocation.
    pub fn judge_batch(&self, items: &[JudgeRequest]) -> Vec<Verdict> {
        if items.is_empty() {
            return vec![];
        }
        if items.len() == 1 || self.preferred_batch_size() <= 1 {
            return items.iter().map(|item| self.judge_with(&item.source, &item.family)).collect();
        }
        let ido_batch = is_ido_c_plan(&self.plan);
        let pre: Option<&PreprocessedPrelude> = if ido_batch {
            None
        } else {
            // Ensure `prelude.i` skip-cpp is initialized and self-verified before attempting batch compilation.
            let prelude_ready = self
                .compile_cache
                .prelude
                .get()
                .and_then(|opt| opt.as_ref())
                .map(|pre| pre.verified.load(Ordering::Acquire));
            match prelude_ready {
                Some(1) => {}
                Some(2) => {
                    return items.iter().map(|item| self.judge_with(&item.source, &item.family)).collect();
                }
                Some(0) | None => {
                    if self.compile_cache.prelude.get().is_some() && prelude_ready.is_none() {
                        // Prelude probe already ran and returned None: skip-cpp unavailable.
                        return items.iter().map(|item| self.judge_with(&item.source, &item.family)).collect();
                    }
                    // Warm up and self-verify prelude (and cc1|as) using the first candidate solo, then batch the rest.
                    let first = self.judge_with(&items[0].source, &items[0].family);
                    let mut rest = self.judge_batch(&items[1..]);
                    let mut all = Vec::with_capacity(items.len());
                    all.push(first);
                    all.append(&mut rest);
                    return all;
                }
                _ => {
                    return items.iter().map(|item| self.judge_with(&item.source, &item.family)).collect();
                }
            }
            let Some(pre) = self.compile_cache.prelude.get().and_then(|opt| opt.as_ref()) else {
                return items.iter().map(|item| self.judge_with(&item.source, &item.family)).collect();
            };
            Some(pre)
        };
        let Some(target_name) = self.plan.target["name"].as_str() else {
            return items.iter().map(|item| self.judge_with(&item.source, &item.family)).collect();
        };

        let started = Instant::now();
        let baseline = self.best.load(Ordering::Relaxed);
        let mut natives: Vec<Option<Native>> = vec![None; items.len()];
        let mut dup_of: Vec<Option<usize>> = vec![None; items.len()];
        let mut seen_in_batch: HashMap<String, usize> = HashMap::with_capacity(items.len());
        let mut eligible: Vec<(usize, String, String)> = Vec::with_capacity(items.len());
        let mut solo_work: Vec<(usize, String)> = Vec::new();
        static EMPTY_MACROS: LazyLock<HashSet<String>> = LazyLock::new(HashSet::new);
        let macros: &HashSet<String> = pre.map_or(&*EMPTY_MACROS, |p| &p.macros);

        for (idx, item) in items.iter().enumerate() {
            let canonical = if mentions_alias(&item.source, &self.plan.aliases) {
                rename_aliases(&item.source, &self.plan.aliases, target_name)
            } else {
                item.source.clone()
            };
            if check_source(&canonical, self.plan.max_bytes).is_err() {
                natives[idx] = Some(Native::Rejected);
                continue;
            }
            let cache_key = crate::deep_permute::fnv(&canonical);
            if let Some(hit) = self
                .source_cache
                .lock()
                .unwrap()
                .get(&cache_key)
                .and_then(|(s, v)| (*s == canonical).then(|| v.clone()))
            {
                match hit {
                    CachedNative::Failed => {
                        natives[idx] = Some(Native::Failed);
                        continue;
                    }
                    CachedNative::Scored { linked, has_rows: true } => {
                        natives[idx] = Some(Native::Scored(linked));
                        continue;
                    }
                    CachedNative::Scored { has_rows: false, .. } => {}
                }
            }
            if let Some(&first_idx) = seen_in_batch.get(&canonical) {
                dup_of[idx] = Some(first_idx);
                continue;
            }
            seen_in_batch.insert(canonical.clone(), idx);

            if let Some(stripped) = strip_comments_if_cpp_free(&canonical, macros) {
                if prepare_batch_candidate(&stripped, target_name, "__decomp_cand_0").is_some() {
                    eligible.push((idx, canonical, stripped));
                    continue;
                }
            }
            solo_work.push((idx, canonical));
        }

        if eligible.len() >= 2 {
            let batch_natives = self.eval_batch_recursive(pre, target_name, &eligible);
            for ((idx, _, _), native) in eligible.into_iter().zip(batch_natives) {
                natives[idx] = Some(native);
            }
        } else if let Some((idx, canonical, _)) = eligible.into_iter().next() {
            natives[idx] = Some(self.native_only_canonical(&canonical, true, true));
        }

        for (idx, canonical) in solo_work {
            natives[idx] = Some(self.native_only_canonical(&canonical, true, true));
        }

        for idx in 0..items.len() {
            if let Some(first_idx) = dup_of[idx] {
                natives[idx] = natives[first_idx].clone();
            }
        }

        items
            .iter()
            .zip(natives)
            .map(|(item, native)| {
                let native = native.unwrap_or(Native::Failed);
                self.finish_native(&item.source, &item.family, native, baseline, started)
            })
            .collect()
    }

    /// Keep a candidate's difference rows until the search takes them (at most `MAX_PENDING_ROWS` are waiting at any time).
    fn keep_rows(&self, source: &str, rows: &[[String; 3]]) {
        if rows.is_empty() {
            return;
        }
        let mut kept = self.rows.lock().unwrap();
        if kept.len() >= MAX_PENDING_ROWS {
            kept.clear();
            kept.shrink_to_fit();
        }
        kept.insert(crate::deep_permute::fnv(source), rows.to_vec());
    }

    /// Take the difference rows kept for the candidate with this id.
    pub fn take_rows(&self, id: u64) -> Option<Vec<[String; 3]>> {
        self.rows.lock().unwrap().remove(&id)
    }

    /// Keep what a candidate linked to until the search takes it with the verdict (at most `MAX_PENDING_OUTPUTS` are waiting at any time).
    fn keep_output(&self, source: &str, output: &str) {
        if output.is_empty() {
            return;
        }
        let mut kept = self.outputs.lock().unwrap();
        if kept.len() >= MAX_PENDING_OUTPUTS {
            kept.clear();
            kept.shrink_to_fit();
        }
        kept.insert(crate::deep_permute::fnv(source), output.to_string());
    }

    /// Take the output token kept for the candidate with this id.
    pub fn take_output(&self, id: u64) -> Option<String> {
        self.outputs.lock().unwrap().remove(&id)
    }

    /// Release ephemeral per-turn buffers once the search ends so nothing lingers while threads wind down.
    pub fn clear_ephemeral(&self) {
        *self.record_flusher.lock().unwrap() = None;
        {
            let mut rows = self.rows.lock().unwrap();
            rows.clear();
            rows.shrink_to_fit();
        }
        {
            let mut outputs = self.outputs.lock().unwrap();
            outputs.clear();
            outputs.shrink_to_fit();
        }
        {
            let mut cache = self.source_cache.lock().unwrap();
            cache.clear();
            cache.shrink_to_fit();
        }
        {
            let mut asm_cache = self.asm_cache.lock().unwrap();
            asm_cache.clear();
            asm_cache.shrink_to_fit();
        }
        {
            let mut records = self.records.lock().unwrap();
            records.pending.clear();
            records.pending.shrink_to_fit();
            records.bases.clear();
            records.bases.shrink_to_fit();
            records.outputs.clear();
            records.outputs.shrink_to_fit();
        }
    }

    pub fn summary(&self) -> String {
        let c = &self.counters;
        let batch_c = c.batch_compiles.load(Ordering::Relaxed);
        let batch_n = c.batch_candidates.load(Ordering::Relaxed);
        let batch_s = c.batch_splits.load(Ordering::Relaxed);
        let asm_h = c.asm_dedup_hits.load(Ordering::Relaxed);
        let mut extra = String::new();
        if batch_c > 0 || batch_s > 0 {
            extra.push_str(&format!(", batch {batch_n} cands in {batch_c} compiles ({batch_s} splits)"));
        }
        if asm_h > 0 {
            extra.push_str(&format!(", {asm_h} asm-dedup hits"));
        }
        format!(
            "native {} judged here ({} improved natively), {} rejected by the source check, {} did not compile, {} judged by the app (could be kept: {}, declined: {}), {} disagreements{extra}",
            c.native.load(Ordering::Relaxed),
            c.native_improved.load(Ordering::Relaxed),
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

    fn preferred_batch_size(&self) -> usize {
        self.0.preferred_batch_size()
    }

    fn judge_batch(&self, items: &[JudgeRequest]) -> Vec<Verdict> {
        self.0.judge_batch(items)
    }

    fn judge_family(&self, source: &str, family: &str) -> Verdict {
        self.0.judge_with(source, family)
    }

    fn rows_of(&self, id: u64) -> Option<Vec<[String; 3]>> {
        self.0.take_rows(id)
    }

    fn output_of(&self, id: u64) -> Option<String> {
        self.0.take_output(id)
    }

    fn stop(&self, grace: Duration) {
        self.0.stopped.store(true, Ordering::Relaxed);
        self.0.flush_records(true); // before the app's judge ends: the records of the last second are written too
        self.0.clear_ephemeral();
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

    async fn read_bytes(&mut self, address: i64, size: usize) -> Result<Option<Vec<u8>>, String> {
        Ok(self.0.read(address, size)?.map(<[u8]>::to_vec))
    }

    async fn resolve_name(&mut self, name: &str) -> Result<Option<i64>, String> {
        Ok(self.0.resolve(name))
    }

    async fn name_at(&mut self, address: i64) -> Result<(String, i64), String> {
        Ok(self.0.name_at(address))
    }

    async fn label(&mut self, address: i64) -> Result<String, String> {
        Ok(self.0.label(address))
    }

    async fn library_name(&mut self, name: &str) -> Result<bool, String> {
        Ok(self.0.library_name(name))
    }

    async fn next_start(&mut self, address: i64) -> Result<Option<i64>, String> {
        Ok(self.0.next_start(address))
    }
}

/// Poll an always-ready future (like `mips_rom::link_bytes_prepared` over synchronous `ProjectReader`) without starting a Tokio runtime.
fn block_on_ready<F: std::future::Future>(future: F) -> F::Output {
    use std::task::{Context, Poll, RawWaker, RawWakerVTable, Waker};
    const VTABLE: RawWakerVTable = RawWakerVTable::new(|p| RawWaker::new(p, &VTABLE), |_| {}, |_| {}, |_| {});
    let waker = unsafe { Waker::from_raw(RawWaker::new(std::ptr::null(), &VTABLE)) };
    let mut cx = Context::from_waker(&waker);
    let mut future = std::pin::pin!(future);
    match future.as_mut().poll(&mut cx) {
        Poll::Ready(out) => out,
        Poll::Pending => panic!("synchronous ROM reader returned Pending"),
    }
}

/// Same `rs1:<sha256>` fingerprint as `format!("{}\n{}", hex(&code), json!(relocs))` without building intermediate JSON Values.
fn fingerprint_linked(code: &[u8], relocs: &[mips_diff::Reloc]) -> String {
    struct HashWriter(Sha256);
    impl std::io::Write for HashWriter {
        fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
            self.0.update(buf);
            Ok(buf.len())
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut hasher = HashWriter(Sha256::new());
    let mut buf = [0u8; 64];
    for chunk in code.chunks(32) {
        for (i, &b) in chunk.iter().enumerate() {
            buf[i * 2] = HEX[(b >> 4) as usize];
            buf[i * 2 + 1] = HEX[(b & 0xf) as usize];
        }
        hasher.0.update(&buf[..chunk.len() * 2]);
    }
    hasher.0.update(b"\n");
    let _ = serde_json::to_writer(&mut hasher, relocs);
    format!("rs1:{}", hex(&hasher.0.finalize()))
}


/// The usage `deep-judge-score --help` prints. `--plan-per-line` in it is what the app probes for before it asks this process to
/// score its pre-search profile checks (app/native_profile_judge.py).
pub const SCORE_USAGE: &str = "usage: decomp-mcp-gateway deep-judge-score --judge-plan <file>\n       decomp-mcp-gateway deep-judge-score --plan-per-line\n\nReads {\"source\": ...} lines (with --plan-per-line, {\"plan\": <file>, \"source\": ...}) on stdin and prints one native verdict per line.\nA request with \"detail\": true also gets the miss's rows and link problems (--detail).";

pub(crate) fn load_shared(path: &str) -> Result<Arc<Shared>, String> {
    struct None_;
    impl Judge for None_ {
        fn judge(&self, _source: &str) -> Verdict {
            Verdict::default()
        }
    }
    let plan = Plan::load(Path::new(path))?;
    let (link, score_link, batch_link) = Shared::rom_linkers_with_score(&plan)?;
    Ok(Shared::new_full(plan, link, score_link, batch_link, Arc::new(None_), None))
}

/// One request's native verdict. With `"detail": true` a scored reply also carries the judge's difference rows and the link's problems:
/// the compiler preflight (app/matching_preflight.py) reads both from a miss to choose its next profiles, so a lane need not compile
/// and score the saved C again in Python.
pub(crate) fn verdict_json(shared: &Shared, source: &str, detail: bool) -> Value {
    match shared.native_only_with_rows(source, detail) {
        Native::Scored(linked) if detail => json!({"result": "scored", "score": if linked.exact { 0 } else { linked.score.max(1) }, "exact": linked.exact, "output": linked.output, "rows": linked.rows, "problems": linked.problems}),
        Native::Scored(linked) => json!({"result": "scored", "score": if linked.exact { 0 } else { linked.score.max(1) }, "exact": linked.exact, "output": linked.output}),
        Native::Rejected => json!({"result": "rejected"}),
        Native::Failed => json!({"result": "failed"}),
        Native::Declined(why) => json!({"result": "declined", "why": why}),
    }
}

/// `decomp-mcp-gateway deep-judge-score --judge-plan <file>`: reads `{"source": ...}` lines on stdin and prints what the native
/// path alone says (`{"result": "scored", "score", "exact"}`, `"rejected"`, `"failed"` or `{"result": "declined", "why"}`), without
/// any app judge behind it. The differential test (tests/test_deep_judge_plan.py) compares it with the app's own score.
///
/// `--plan-per-line`: each line names its plan too (`{"plan": <file>, "source": ...}`; plans are loaded once per file). The deep
/// permuter's pre-search profile checks (the other compiler profiles, the profile probe, the optimisation climb) score their misses
/// here when the Rust search takes the function, one plan per compiler profile, so the Python lane waits instead of linking and
/// scoring each compile itself. A plan that cannot be loaded answers `{"result": "declined"}` and the app judges that request.
pub fn score_serve(args: &[String]) -> i32 {
    use std::collections::HashMap;
    use std::io::{BufRead, Write};
    let fixed = match args {
        [flag] if flag == "--help" || flag == "-h" => {
            println!("{SCORE_USAGE}");
            return 0;
        }
        [flag] if flag == "--plan-per-line" => None,
        [flag, path] if flag == "--judge-plan" => match load_shared(path) {
            Ok(shared) => Some(shared),
            Err(message) => {
                eprintln!("{message}");
                return 1;
            }
        },
        _ => {
            eprintln!("{SCORE_USAGE}");
            return 2;
        }
    };
    let mut plans: HashMap<String, Result<Arc<Shared>, String>> = HashMap::new();
    let stdin = std::io::stdin();
    let mut out = std::io::stdout().lock();
    for line in stdin.lock().lines() {
        let Ok(line) = line else { return 1 };
        let Ok(request) = serde_json::from_str::<Value>(&line) else { continue };
        let source = request["source"].as_str().unwrap_or("");
        let detail = request["detail"].as_bool().unwrap_or(false);
        let reply = match &fixed {
            Some(shared) => verdict_json(shared, source, detail),
            None => {
                let path = request["plan"].as_str().unwrap_or("").to_string();
                match plans.entry(path.clone()).or_insert_with(|| load_shared(&path)) {
                    Ok(shared) => verdict_json(shared, source, detail),
                    Err(why) => json!({"result": "declined", "why": why.clone()}),
                }
            }
        };
        if writeln!(out, "{reply}").and_then(|_| out.flush()).is_err() {
            return 1;
        }
    }
    0
}

/// `decomp-mcp-gateway deep-judge-batch [--workers N]`: judges `{"id", "plan": <file>, "source"}` lines on stdin natively, many at once on
/// its own worker threads, and prints `{"id", "result", ...}` for each as it finishes (not in order). A plan is loaded once and shared by
/// every job that names it. `deep-judge-score --plan-per-line` answers the same requests one at a time: the first moves of a deep search
/// (one C under every compiler profile, a climb's children) ask for dozens at once, and waiting on one compile after another was most of
/// their time. Like it, the native path alone answers (no app judge behind it).
pub fn batch_serve(args: &[String]) -> i32 {
    use std::io::{BufRead, Write};
    use std::sync::mpsc;
    let mut workers = std::thread::available_parallelism().map(|n| n.get().min(4)).unwrap_or(2);
    let mut rest = args.iter();
    while let Some(flag) = rest.next() {
        match (flag.as_str(), rest.next().map(|text| text.parse::<usize>())) {
            ("--workers", Some(Ok(count))) if count >= 1 => workers = count.min(64),
            ("--help", _) | ("-h", _) => {
                println!("usage: decomp-mcp-gateway deep-judge-batch [--workers N]  (stdin: {{\"id\", \"plan\", \"source\"}} lines; stdout: {{\"id\", \"result\"}} lines)");
                return 0;
            }
            _ => {
                eprintln!("usage: decomp-mcp-gateway deep-judge-batch [--workers N]");
                return 2;
            }
        }
    }
    type Plans = Mutex<HashMap<String, Result<Arc<Shared>, String>>>;
    fn shared_for(plans: &Plans, path: &str) -> Result<Arc<Shared>, String> {
        plans.lock().unwrap().entry(path.to_string()).or_insert_with(|| load_shared(path)).clone()
    }
    let plans: Arc<Plans> = Arc::new(Mutex::new(HashMap::new()));
    let (send, receive) = mpsc::channel::<Value>();
    let receive = Arc::new(Mutex::new(receive));
    let out = Arc::new(Mutex::new(std::io::stdout()));
    let handles: Vec<_> = (0..workers)
        .map(|_| {
            let (plans, receive, out) = (Arc::clone(&plans), Arc::clone(&receive), Arc::clone(&out));
            std::thread::spawn(move || loop {
                let job = match receive.lock().unwrap().recv() {
                    Ok(job) => job,
                    Err(_) => break,
                };
                let mut reply = match job["plan"].as_str().map(|path| shared_for(&plans, path)) {
                    Some(Ok(shared)) => verdict_json(&shared, job["source"].as_str().unwrap_or(""), job["detail"].as_bool().unwrap_or(false)),
                    Some(Err(message)) => json!({"result": "declined", "why": message}),
                    None => json!({"result": "declined", "why": "the job names no plan"}),
                };
                reply["id"] = job["id"].clone();
                let mut out = out.lock().unwrap();
                if writeln!(out, "{reply}").and_then(|_| out.flush()).is_err() {
                    break;
                }
            })
        })
        .collect();
    for line in std::io::stdin().lock().lines() {
        let Ok(line) = line else { break };
        if let Ok(job) = serde_json::from_str::<Value>(&line) {
            if send.send(job).is_err() {
                break;
            }
        }
    }
    drop(send);
    for handle in handles {
        let _ = handle.join();
    }
    0
}

#[cfg(test)]
mod tests {
    #[test]
    fn a_cache_of_large_results_is_bounded_by_bytes_as_well_as_entries() {
        let mut cache = super::Bounded::new(10, 1000);
        cache.insert(1, "a", 600);
        cache.insert(2, "b", 300);
        assert_eq!((cache.get(&1), cache.bytes), (Some(&"a"), 900));
        cache.insert(2, "c", 400);
        assert_eq!((cache.get(&2), cache.bytes), (Some(&"c"), 1000), "a replaced entry is counted once");
        cache.insert(3, "d", 1);
        assert_eq!((cache.get(&1), cache.bytes), (None, 1), "over the byte limit the cache starts again");
        cache.insert(4, "e", 1001);
        assert_eq!((cache.get(&4), cache.bytes), (None, 1), "one entry over the limit is not kept");
        let mut few = super::Bounded::new(2, 1000);
        for key in 0..3 {
            few.insert(key, "f", 1);
        }
        assert_eq!(few.map.len(), 1);
    }

    use super::*;
    use std::sync::Mutex;

    #[test]
    fn the_score_usage_names_the_flag_the_app_probes_for() {
        assert!(SCORE_USAGE.contains("--plan-per-line"));
        assert!(SCORE_USAGE.contains("--detail"));
        assert_eq!(score_serve(&["--help".to_string()]), 0);
        assert_eq!(score_serve(&["--nonsense".to_string()]), 2);
    }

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
            direct_steps: vec![],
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
            cplusplus_retry: false,
            processor: "mips".into(),
            objdiff: None,
            context_version: None,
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

    #[test]
    fn an_objdiff_plans_later_steps_run_on_the_private_object_and_its_intermediate_files() {
        let stage = scratch("post");
        let project = stage.join("project");
        std::fs::create_dir_all(project.join("src")).unwrap();
        let mut judge = plan(&stage, &["/bin/sh", "-c", "cp \"$0\" \"$1\"", "{src}", "{obj}.i"]);
        let block = json!({"cwd": project, "source_dir": project.join("src"), "source_token": "src/a.c", "extension": ".c",
            "before": "int f(void) { return 0; }\n", "start": 0, "end": 25, "function_names": ["f"], "target": "/t.o", "exe": "/x",
            "options": [], "symbol": "f", "n_insns": 1, "protected": [], "cheat": "INCLUDE_ASM",
            "post": [["/bin/sh", "-c", "tr a-z A-Z < \"$0\" > \"$1\"", "{obj}.i", "{obj}.s"], ["/bin/sh", "-c", "cp \"$0\" \"$1\"", "{obj}.s", "{obj}"]]});
        judge.objdiff = Some(crate::deep_objdiff::ObjdiffPlan::from_value(&block).unwrap());
        let job = stage.join("jobs").join("1");
        let stopped = AtomicBool::new(false);
        let Compiled::Object { bytes: object, .. } = compile(&judge, "int f(void) { return 1; }", &job, &stopped).unwrap() else { panic!("did not compile") };
        let text = String::from_utf8(object).unwrap();
        assert!(text.contains("INT F(VOID) { RETURN 1; }"), "each step ran, in order, on the job's own files: {text}");
        assert!(job.join("func.o.i").is_file() && job.join("func.o.s").is_file(), "the intermediate files are the job's");
        assert_eq!(std::fs::read_dir(project.join("src")).unwrap().count(), 0, "nothing stays beside the real source");
        // a later step that fails is a compile failure
        let mut failing = block.clone();
        failing["post"] = json!([["/bin/sh", "-c", "exit 1"]]);
        judge.objdiff = Some(crate::deep_objdiff::ObjdiffPlan::from_value(&failing).unwrap());
        assert!(matches!(compile(&judge, "int f(void) { return 1; }", &job, &stopped).unwrap(), Compiled::Failed { .. }));
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn an_asm_processor_compile_reads_its_first_pass_and_names_the_trees_file() {
        // asm-processor's first pass prints `#line 1 "<the file it read>"` and the file; the compile reads that output; the second
        // pass works on the object. The plan's `#line` is left out and the private file's name becomes the tree's.
        let stage = scratch("asmproc");
        let project = stage.join("project");
        std::fs::create_dir_all(project.join("src")).unwrap();
        let first = "printf '#line 1 \"%s\"\n' \"$0\"; cat \"$0\"";
        let mut judge = plan(&stage, &["/bin/sh", "-c", first, "{src}"]);
        let block = json!({"cwd": project, "source_dir": project.join("src"), "source_token": "src/a.c", "extension": ".c",
            "before": "int f(void) { return 0; }\n", "start": 0, "end": 25, "function_names": ["f"], "target": "/t.o", "exe": "/x",
            "options": [], "symbol": "f", "n_insns": 1, "protected": [], "cheat": "INCLUDE_ASM", "asm_processor": true,
            "post": [["/bin/sh", "-c", "cp \"$0\" \"$1\" && echo pass2 >> \"$1\"", "{obj}.asmproc.c", "{obj}"]],
            "stdout": ["{obj}.asmproc.c", null]});
        judge.objdiff = Some(crate::deep_objdiff::ObjdiffPlan::from_value(&block).unwrap());
        let job = stage.join("jobs").join("1");
        let stopped = AtomicBool::new(false);
        let Compiled::Object { bytes: object, .. } = compile(&judge, "int f(void) { return 1; }", &job, &stopped).unwrap() else { panic!("did not compile") };
        assert_eq!(String::from_utf8(object).unwrap(), "#line 1 \"src/a.c\"\nint f(void) { return 1; }\n\npass2\n");
        assert_eq!(std::fs::read_dir(project.join("src")).unwrap().count(), 0, "nothing stays beside the real source");
        let _ = std::fs::remove_dir_all(&stage);
    }

    struct Recorded {
        seen: Mutex<Vec<String>>,
        answer: Mutex<Verdict>,
        batches: Mutex<Vec<(Vec<Value>, serde_json::Map<String, Value>)>>,
    }

    impl Judge for Recorded {
        fn judge(&self, source: &str) -> Verdict {
            self.seen.lock().unwrap().push(source.to_string());
            self.answer.lock().unwrap().clone()
        }

        fn records(&self, items: &[Value], bases: &serde_json::Map<String, Value>) -> usize {
            self.batches.lock().unwrap().push((items.to_vec(), bases.clone()));
            items.len()
        }
    }

    /// A compiler that is a shell script: it "compiles" by copying the candidate (after the header lines) to the object, or fails
    /// when the candidate says FAIL.
    fn fake(stage: &Path, linker: Linker, answer: Verdict, best: Option<i64>) -> (Arc<Shared>, Arc<Recorded>) {
        fake_with(stage, linker, answer, best, false)
    }

    fn fake_with(stage: &Path, linker: Linker, answer: Verdict, best: Option<i64>, cplusplus_retry: bool) -> (Arc<Shared>, Arc<Recorded>) {
        let script = stage.join("cc.sh");
        // CPPONLY compiles only from a .cpp file (a class's method, `new`): the C++ retry's case
        std::fs::write(&script, "#!/bin/sh\ngrep -q FAIL \"$1\" && exit 1\ncase \"$1\" in *.c) grep -q CPPONLY \"$1\" && exit 1;; esac\ncp \"$1\" \"$2\"\n").unwrap();
        let _ = Command::new("chmod").arg("+x").arg(&script).status();
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(answer), batches: Mutex::new(vec![]) });
        let mut judge = plan(stage, &["/bin/sh", script.to_str().unwrap(), "{src}", "{obj}"]);
        judge.cplusplus_retry = cplusplus_retry;
        (Shared::new(judge, linker, recorder.clone(), best), recorder)
    }

    // The fake "object" is the candidate's text, which is not an ELF file: `needs_unmangle` declines it, so these tests drive the
    // pieces they can without a real object (the real objects are judged by tests/test_deep_judge_plan.py against the app).
    #[test]
    fn the_output_of_a_natively_judged_candidate_is_kept_until_the_search_takes_it() {
        let stage = scratch("output");
        let (shared, _) = fake(&stage, Box::new(|_| Err("no".into())), Verdict::default(), Some(100));
        shared.keep_output("int f(void) { return 1; }", "rs1:aa");
        shared.keep_output("int g(void) { return 2; }", ""); // nothing to say, nothing kept
        let judge = NativeJudge(shared);
        let id = crate::deep_permute::fnv("int f(void) { return 1; }");
        assert_eq!(judge.output_of(id), Some("rs1:aa".to_string()));
        assert_eq!(judge.output_of(id), None, "taken once");
        assert_eq!(judge.output_of(crate::deep_permute::fnv("int g(void) { return 2; }")), None);
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn the_rows_of_a_natively_judged_candidate_are_kept_until_the_search_takes_them() {
        let stage = scratch("rows");
        let (shared, _) = fake(&stage, Box::new(|_| Err("no".into())), Verdict::default(), Some(100));
        let rows = vec![["r".to_string(), "addu $s0, $a0, $a1".to_string(), "addu $s1, $a0, $a1".to_string()]];
        shared.keep_rows("int f(void) { return 1; }", &rows);
        shared.keep_rows("int g(void) { return 2; }", &[]); // no rows, nothing kept
        let judge = NativeJudge(shared);
        let id = crate::deep_permute::fnv("int f(void) { return 1; }");
        assert_eq!(judge.rows_of(id), Some(rows));
        assert_eq!(judge.rows_of(id), None, "taken once");
        assert_eq!(judge.rows_of(crate::deep_permute::fnv("int g(void) { return 2; }")), None);
        let _ = std::fs::remove_dir_all(&stage);
    }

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
    fn a_candidate_mentions_an_old_name_only_as_an_identifier_outside_comments_and_strings_as_the_app_renames_it() {
        let golden: Value = serde_json::from_str(include_str!("../../tests/golden/alias_mentions.json")).unwrap();
        let aliases: Vec<String> = golden["aliases"].as_array().unwrap().iter().map(|a| a.as_str().unwrap().to_string()).collect();
        let cases = golden["cases"].as_array().unwrap();
        assert!(cases.len() >= 10);
        for case in cases {
            let source = case["source"].as_str().unwrap();
            assert_eq!(mentions_alias(source, &aliases), case["mentions"].as_bool().unwrap(), "{source:?}");
            let name = golden["name"].as_str().unwrap();
            assert_eq!(rename_aliases(source, &aliases, name), case["renamed"].as_str().unwrap(), "{source:?}");
        }
    }

    #[test]
    fn a_c_source_that_does_not_compile_is_retried_as_cplusplus_here_as_the_app_does() {
        let stage = scratch("cplusplus");
        let answer = Verdict { score: Some(7), matched: false, fatal: None };
        let (shared, recorder) = fake_with(&stage, Box::new(|_| Err("no".into())), answer.clone(), Some(100), true);
        // fails as C and as C++: no score, and the app's judge is never asked (before, every such failure started it)
        assert_eq!(shared.judge_one("FAIL"), Verdict::default());
        assert!(recorder.seen.lock().unwrap().is_empty());
        assert_eq!((shared.counters.failed.load(Ordering::Relaxed), shared.counters.delegated.load(Ordering::Relaxed)), (1, 0));
        // compiles only as C++: the retry's object goes on (here, a fake object the link declines, so the app judges it)
        assert_eq!(shared.judge_one("int f(void) { CPPONLY; }"), answer);
        assert_eq!(shared.counters.failed.load(Ordering::Relaxed), 1, "the C++ compile succeeded");
        // a toolchain that does not compile C++ never retries
        let other = scratch("cplusplus-off");
        let (shared, recorder) = fake_with(&other, Box::new(|_| Err("no".into())), answer, Some(100), false);
        assert_eq!(shared.judge_one("int f(void) { CPPONLY; }"), Verdict::default());
        assert!(recorder.seen.lock().unwrap().is_empty());
        assert_eq!(shared.counters.failed.load(Ordering::Relaxed), 1);
        let _ = std::fs::remove_dir_all(&stage);
        let _ = std::fs::remove_dir_all(&other);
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
        let (shared, recorder) = fake(&stage, Box::new(|_| Ok(Linked { exact: true, score: 0, output: String::new(), rows: vec![], problems: vec![] })), answer.clone(), Some(50));
        // inject the objects the real path would see: bypass the compile by calling the decision directly
        let verdict = {
            let linked = Linked { exact: true, score: 0, output: String::new(), rows: vec![], problems: vec![] };
            if linked.exact || 7 < shared.best().unwrap() { shared.authoritative("x", Some(linked)) } else { unreachable!() }
        };
        assert_eq!(verdict, answer);
        assert_eq!(recorder.seen.lock().unwrap().as_slice(), ["x"]);
        assert_eq!(shared.best(), Some(0));
        assert_eq!(shared.counters.mismatches.load(Ordering::Relaxed), 0);
        // a native score the app disagrees with is counted, and the app's answer is the one returned
        *recorder.answer.lock().unwrap() = Verdict { score: Some(9), matched: false, fatal: None };
        let verdict = shared.authoritative("y", Some(Linked { exact: false, score: 4, output: String::new(), rows: vec![], problems: vec![] }));
        assert_eq!(verdict.score, Some(9));
        assert_eq!(shared.counters.mismatches.load(Ordering::Relaxed), 1);
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn stop_ends_a_compile_and_the_app_judge_together() {
        let stage = scratch("stop");
        let mut slow = plan(&stage, &["/bin/sleep", "30"]);
        slow.timeout = Duration::from_secs(60);
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()), batches: Mutex::new(vec![]) });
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
    fn a_natively_judged_miss_leaves_a_record_sent_in_one_batch_with_the_base_it_was_measured_against() {
        let stage = scratch("records");
        let (shared, recorder) = fake(&stage, Box::new(|_| Err("no".into())), Verdict::default(), Some(100));
        shared.keep_records("int f(void) { return 0; }");
        let base = sha("int f(void) { return 0; }");
        // compile failures and source-check refusals are records too: `Search._score` counts them as failed trials
        shared.judge_with("FAIL", "reorder");
        shared.judge_with("int f(void) { asm(\"nop\"); }", "swap");
        // a scored miss (the fake object is not an ELF, so this is what `judge_with` does after the link)
        shared.record("int f(void) { return 1; }", "reorder", Some(30), 100, Some("rs1:aa".into()), Instant::now());
        // no family: nothing is counted for it
        shared.judge_with("FAIL FAIL", "");
        assert!(recorder.batches.lock().unwrap().is_empty(), "records wait for a batch or a second");
        shared.flush_records(true);
        let batches = recorder.batches.lock().unwrap();
        assert_eq!(batches.len(), 1);
        let (items, bases) = &batches[0];
        assert_eq!(items.len(), 3);
        assert_eq!((items[0]["family"].as_str(), items[0]["score"].clone(), items[0]["output"].clone()), (Some("reorder"), Value::Null, Value::Null));
        assert_eq!(items[1]["family"], "swap");
        assert_eq!(items[2]["score"], 30);
        assert_eq!((items[2]["baseline"].clone(), items[2]["output"].as_str()), (json!(100), Some("rs1:aa")));
        assert!(items.iter().all(|item| item["base"] == base.as_str()));
        assert_eq!(bases.get(&base).and_then(Value::as_str), Some("int f(void) { return 0; }"));
        drop(batches);
        shared.flush_records(true);
        assert_eq!(recorder.batches.lock().unwrap().len(), 1, "nothing pending, nothing sent");
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn natively_written_records_land_in_the_database_and_never_reach_the_apps_judge() {
        let stage = scratch("native-records");
        let (shared, recorder) = fake(&stage, Box::new(|_| Err("no".into())), Verdict::default(), Some(100));
        let db = stage.join("project.sqlite3");
        {
            let conn = rusqlite::Connection::open(&db).unwrap();
            conn.execute_batch(
                "PRAGMA journal_mode=WAL; CREATE TABLE functions(id INTEGER PRIMARY KEY, best_source TEXT); CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
                 INSERT INTO functions VALUES(7,'int f(void) { return 0; }');",
            )
            .unwrap();
        }
        shared.keep_records("int f(void) { return 0; }");
        shared.write_records_natively(&db, 7, "scope-1").unwrap();
        shared.judge_with("FAIL", "reorder");
        shared.record("int f(void) { return 1; }", "reorder", Some(130), 100, Some("rs1:aa".into()), Instant::now());
        shared.flush_records(true);
        assert!(recorder.batches.lock().unwrap().is_empty(), "the app's judge is not asked to write them");
        let conn = rusqlite::Connection::open(&db).unwrap();
        let (attempted, failed, worse): (i64, i64, i64) =
            conn.query_row("SELECT attempted,failed,worse FROM repair_input_effects WHERE family='reorder'", [], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?))).unwrap();
        assert_eq!((attempted, failed, worse), (2, 1, 1));
        let saved: String = conn.query_row("SELECT value FROM settings WHERE key='agent-output-history:7'", [], |row| row.get(0)).unwrap();
        assert!(saved.contains("rs1:aa") && saved.contains("scope-1"));
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn a_kept_improvement_becomes_the_base_and_its_output_the_prior_of_what_follows() {
        let stage = scratch("rebase");
        let answer = Verdict { score: Some(40), matched: false, fatal: None };
        let (shared, recorder) = fake(&stage, Box::new(|_| Ok(Linked { exact: false, score: 40, output: "rs1:new".into(), rows: vec![], problems: vec![] })), answer, Some(100));
        shared.keep_records("int f(void) { return 0; }");
        // the app keeps a candidate that beat the best: it is what later candidates are measured against
        let verdict = shared.authoritative_for("int f(void) { return 5; }", Some(Linked { exact: false, score: 40, output: "rs1:new".into(), rows: vec![], problems: vec![] }), "reorder");
        assert_eq!(verdict.score, Some(40));
        shared.record("int f(void) { return 6; }", "swap", Some(60), 40, Some("rs1:other".into()), Instant::now());
        shared.flush_records(true);
        let batches = recorder.batches.lock().unwrap();
        let item = &batches[0].0[0];
        assert_eq!(item["base"], sha("int f(void) { return 5; }").as_str());
        assert_eq!((item["prior"].as_str(), item["baseline"].clone()), (Some("rs1:new"), json!(40)));
        assert_eq!(batches[0].1.get(&sha("int f(void) { return 5; }")).and_then(Value::as_str), Some("int f(void) { return 5; }"));
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn records_flush_on_a_full_batch_and_when_the_search_stops_and_not_when_switched_off() {
        let stage = scratch("flush");
        let (shared, recorder) = fake(&stage, Box::new(|_| Err("no".into())), Verdict::default(), Some(100));
        shared.keep_records("int f;");
        for index in 0..RECORD_BATCH {
            shared.record(&format!("int f{index};"), "swap", Some(50), 100, None, Instant::now());
        }
        assert_eq!(recorder.batches.lock().unwrap().len(), 1, "a full batch goes by itself");
        assert_eq!(recorder.batches.lock().unwrap()[0].0.len(), RECORD_BATCH);
        shared.record("int g;", "swap", Some(50), 100, None, Instant::now());
        NativeJudge(shared).stop(Duration::from_millis(50));
        assert_eq!(recorder.batches.lock().unwrap().len(), 2, "stopping writes the rest");
        let _ = std::fs::remove_dir_all(&stage);

        let stage = scratch("off");
        let (shared, recorder) = fake(&stage, Box::new(|_| Err("no".into())), Verdict::default(), Some(100));
        shared.judge_with("FAIL", "swap"); // keep_records was never called
        shared.flush_records(true);
        assert!(recorder.batches.lock().unwrap().is_empty());
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn names_the_unmangler_rewrites_are_recognised_and_unreadable_objects_are_declined() {
        assert!(needs_unmangle(b"not an elf"));
        // nothing a mangled name could be in: the object as it is (elfobj.unmangle's first test)
        let names: serde_json::Map<String, Value> = serde_json::from_value(json!({"func_00123456": 1})).unwrap();
        assert_eq!(unmangle(b"plain", &names).as_deref(), Some(&b"plain"[..]));
        assert_eq!(unmangle(b"x__4CPedi", &names), None, "an object that may hold one and cannot be read is the app's");
        let known = |name: &str| names.contains_key(name) || AUTO_NAME.is_match(name);
        assert_eq!(itanium_name("N4CPed13func_00123456Ei", &known), Some("func_00123456"));
        assert_eq!(snc_name("__0fECPedNfunc_00123456i", &known), Some("func_00123456"));
        assert_eq!(GCC2_MANGLED.captures("func_00123456__4CPedi").map(|m| m[1].to_string()).as_deref(), Some("func_00123456"));
        assert!(known("D_80012340") && known("func_80028380_overlay_001") && !known("$LC0") && !known("_LC0"));
        assert!(MANGLED.is_match("func_00123456__4CPedi") && !MANGLED.is_match("__gnu_compiled_c") && !MANGLED.is_match("func_00123456"));
    }

    #[test]
    fn native_improvement_commits_without_waking_recorder_while_exact_match_still_calls_recorder() {
        let stage = scratch("native-imp");
        let answer = Verdict { score: Some(0), matched: true, fatal: None };
        let (shared, recorder) = fake(&stage, Box::new(|_| Err("no".into())), answer.clone(), Some(100));
        let db = stage.join("project.sqlite3");
        {
            let conn = rusqlite::Connection::open(&db).unwrap();
            conn.execute_batch(
                "PRAGMA journal_mode=WAL;
                 CREATE TABLE text_payloads(hash TEXT PRIMARY KEY, payload BLOB NOT NULL, raw_bytes INTEGER NOT NULL);
                 CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                 CREATE TABLE context_versions(project_id INTEGER, version INTEGER, header TEXT, PRIMARY KEY(project_id, version));
                 CREATE TABLE functions(
                     id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, name TEXT NOT NULL, n_insns INTEGER,
                     status TEXT NOT NULL DEFAULT 'open', best_score INTEGER, best_source TEXT, best_agent_id INTEGER,
                     attempts INTEGER NOT NULL DEFAULT 0, last_checked REAL, last_improved REAL
                 );
                 CREATE TABLE attempts(
                     id INTEGER PRIMARY KEY, function_id INTEGER, agent_id INTEGER, score INTEGER, compiled INTEGER,
                     context_version INTEGER, source TEXT, source_hash TEXT, source_digest TEXT, created_at REAL,
                     via TEXT, handoff_inputs TEXT, diff_digest TEXT, score_before INTEGER, score_improved INTEGER, steering TEXT
                 );
                 INSERT INTO context_versions VALUES(1, 2, '/* h */');
                 INSERT INTO functions(id, project_id, name, n_insns, status, best_score, best_source, attempts)
                 VALUES(7, 1, 'f', 10, 'open', 100, 'int f(void) { return 0; }', 0);",
            )
            .unwrap();
        }
        let notices = Arc::new(Mutex::new(Vec::<(i64, String)>::new()));
        let notices_cb = Arc::clone(&notices);
        shared.keep_records("int f(void) { return 0; }");
        shared.write_records_natively(&db, 7, "scope-1").unwrap();
        shared.enable_native_improvements(
            Some(9),
            Some(2),
            Some(Arc::new(move |score, family| notices_cb.lock().unwrap().push((score, family.to_string())))),
        );

        // Non-matching improvement (0 < 40 < 100): committed natively, recorder NEVER called!
        let linked = Linked { exact: false, score: 40, output: "rs1:imp".into(), rows: vec![], problems: vec![] };
        let verdict = shared
            .commit_native_improvement("int f(void) { return 5; }", &linked, 40, "reorder", 100, Instant::now())
            .expect("handled natively");
        assert_eq!(verdict, Verdict { score: Some(40), matched: false, fatal: None });
        assert!(recorder.seen.lock().unwrap().is_empty(), "recorder must not be woken for non-matching improvement");
        assert_eq!(shared.best(), Some(40));
        assert_eq!(shared.counters.native_improved.load(Ordering::Relaxed), 1);
        assert_eq!(notices.lock().unwrap().as_slice(), &[(40, "reorder".to_string())]);
        // records.base was updated to the new source
        assert_eq!(shared.records.lock().unwrap().base, sha("int f(void) { return 5; }"));
        // DB has the new best_score and attempt
        let conn = rusqlite::Connection::open(&db).unwrap();
        let (db_best, db_agent): (i64, i64) =
            conn.query_row("SELECT best_score, best_agent_id FROM functions WHERE id=7", [], |r| Ok((r.get(0)?, r.get(1)?))).unwrap();
        assert_eq!((db_best, db_agent), (40, 9));

        // Link problems -> declined by commit_native_improvement (falls back to recorder)
        let bad_link = Linked { exact: false, score: 20, output: "rs1:p".into(), rows: vec![], problems: vec!["unresolved sym".into()] };
        assert!(shared.commit_native_improvement("int f(void) { return 6; }", &bad_link, 20, "swap", 40, Instant::now()).is_none());

        // Exact match (score == 0) -> still goes to recorder!
        let exact = Linked { exact: true, score: 0, output: "rs1:exact".into(), rows: vec![], problems: vec![] };
        let match_verdict = shared.authoritative_for("int f(void) { return 7; }", Some(exact), "swap");
        assert_eq!(match_verdict, answer);
        assert_eq!(recorder.seen.lock().unwrap().as_slice(), &["int f(void) { return 7; }"]);

        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn shared_bounds_pending_rows_outputs_and_evicts_old_bases_and_clears_on_stop() {
        let stage = scratch("mem-bounds");
        let mut p = plan(&stage, &["/bin/true"]);
        p.project_inputs = json!({"names": {"foo": 0x80001000i64}, "addresses": {"80001000": ["foo", 4]}});
        p.comparison = json!({"instructions": ["jr $ra", "nop"]});
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()), batches: Mutex::new(vec![]) });
        let shared = Shared::new(p, Box::new(|_| Err("no".into())), recorder.clone(), Some(100));
        // Redundant JSON trees were dropped immediately while `unmangle_names` kept symbol names.
        assert!(shared.plan.project_inputs.is_null());
        assert!(shared.plan.comparison.is_null());
        assert!(shared.unmangle_names.as_ref().is_some_and(|s| s.contains("foo")));

        // `keep_rows` and `keep_output` stay bounded at MAX_PENDING_ROWS / MAX_PENDING_OUTPUTS.
        let sample_row = vec![["r".to_string(), "nop".to_string(), "nop".to_string()]];
        for i in 0..(MAX_PENDING_ROWS + 20) {
            shared.keep_rows(&format!("int f{i}(void) {{ return {i}; }}"), &sample_row);
            shared.keep_output(&format!("int f{i}(void) {{ return {i}; }}"), &format!("rs1:{i}"));
        }
        assert!(shared.rows.lock().unwrap().len() <= MAX_PENDING_ROWS);
        assert!(shared.outputs.lock().unwrap().len() <= MAX_PENDING_OUTPUTS);

        // `flush_records` evicts superseded `records.bases` while keeping the current base.
        shared.keep_records("int base0(void) { return 0; }");
        shared.record("int cand0(void) { return 1; }", "swap", Some(50), 100, Some("rs1:1".into()), Instant::now());
        shared.new_base("int base1(void) { return 2; }", Some("rs1:2".into()));
        assert_eq!(shared.records.lock().unwrap().bases.len(), 2);
        shared.flush_records(true);
        {
            let records = shared.records.lock().unwrap();
            assert_eq!(records.bases.len(), 1);
            assert!(records.bases.contains_key(&sha("int base1(void) { return 2; }")));
        }

        // `NativeJudge::stop` clears ephemeral rows/outputs/records buffers.
        NativeJudge(Arc::clone(&shared)).stop(Duration::from_millis(100));
        assert!(shared.rows.lock().unwrap().is_empty());
        assert!(shared.outputs.lock().unwrap().is_empty());
        assert!(shared.records.lock().unwrap().bases.is_empty());
        assert!(shared.records.lock().unwrap().outputs.is_empty());
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn in_process_sn64_compiles_without_spawning_a_child_gateway_and_respects_stop_and_cxx_retry() {
        let stage = scratch("inline-sn64");
        std::fs::create_dir_all(stage.join("include")).unwrap();
        std::fs::write(stage.join("include/context.h"), "/* ctx */\n").unwrap();

        // Fake SN64 tool files (cc, cxx, cpp, assembler, converter, runner).
        let cc = stage.join("cc1n64.exe");
        let cxx = stage.join("cc1pln64.exe");
        let cpp = stage.join("cppn64.exe");
        let asn = stage.join("asn64.exe");
        for p in [&cc, &cxx, &cpp, &asn] {
            std::fs::write(p, b"tool").unwrap();
        }
        // Fake runner (wibo): dispatches by the fake Windows tool basename.
        let runner = stage.join("wibo.sh");
        std::fs::write(
            &runner,
            "#!/bin/sh\n\
             tool=\"$(basename \"$1\")\"; shift\n\
             out=\"\"\n\
             prev=\"\"\n\
             src=\"\"\n\
             for arg in \"$@\"; do\n\
               if [ \"$prev\" = \"-o\" ]; then out=\"$arg\"; prev=\"\"; continue; fi\n\
               if [ \"$arg\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
               case \"$arg\" in -*) ;; *) src=\"$arg\";; esac\n\
             done\n\
             case \"$tool\" in\n\
               cppn64.exe) cp \"$src\" \"$out\" ;;\n\
               cc1n64.exe)\n\
                 grep -q SLOW \"$src\" && sleep 10\n\
                 grep -q CPPONLY \"$src\" && { echo 'c error' >&2; exit 1; }\n\
                 printf '.ent f\\n j $31\\n nop\\n.end f\\n' > \"$out\" ;;\n\
               cc1pln64.exe)\n\
                 printf '.ent f\\n j $31\\n nop\\n.end f\\n' > \"$out\" ;;\n\
               asn64.exe) printf 'PSYQ' > \"$out\" ;;\n\
               *) exit 1 ;;\n\
             esac\n",
        )
        .unwrap();
        let converter = stage.join("psyq.sh");
        std::fs::write(
            &converter,
            "#!/bin/sh\n\
             out=\"\"\n\
             prev=\"\"\n\
             for arg in \"$@\"; do\n\
               if [ \"$prev\" = \"-o\" ]; then out=\"$arg\"; prev=\"\"; continue; fi\n\
               if [ \"$arg\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
             done\n\
             printf '\\177ELF\\001\\002\\001\\000' > \"$out\"\n",
        )
        .unwrap();
        let _ = Command::new("chmod").args(["+x", runner.to_str().unwrap(), converter.to_str().unwrap()]).status();

        // Point argv[0] at a NON-EXISTENT `decomp-mcp-gateway` path: if deep_judge tried to spawn a child gateway it would fail!
        let mut p = plan(
            &stage,
            &[
                "/nonexistent/decomp-mcp-gateway",
                "sn64",
                "--cc",
                cc.to_str().unwrap(),
                "--cxx",
                cxx.to_str().unwrap(),
                "--cpp",
                cpp.to_str().unwrap(),
                "--assembler",
                asn.to_str().unwrap(),
                "--converter",
                converter.to_str().unwrap(),
                "--runner",
                runner.to_str().unwrap(),
                "{src}",
                "{obj}",
                "{include}",
                "-O2",
            ],
        );
        p.cplusplus_retry = true;
        let stopped = AtomicBool::new(false);

        // 1. Plain C compiles in-process to a big-endian ELF32 object.
        let job1 = stage.join("jobs/1");
        let Compiled::Object { bytes: obj, .. } = compile(&p, "int f(void) { return 0; }", &job1, &stopped).unwrap() else {
            panic!("expected in-process sn64 C compile to succeed");
        };
        assert_eq!(&obj[..6], b"\x7fELF\x01\x02");

        // 2. C failure triggers C++ retry (`func.cpp` -> `cc1pln64.exe`) in-process.
        let job2 = stage.join("jobs/2");
        let Compiled::Object { bytes: obj_cpp, .. } = compile(&p, "int f(void) { CPPONLY; }", &job2, &stopped).unwrap() else {
            panic!("expected in-process sn64 C++ retry to succeed");
        };
        assert_eq!(&obj_cpp[..6], b"\x7fELF\x01\x02");

        // 3. External stop aborts an in-progress in-process sn64 compile promptly without retrying.
        let job3 = stage.join("jobs/3");
        let stop_flag = Arc::new(AtomicBool::new(false));
        let stop_bg = Arc::clone(&stop_flag);
        let killer = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(120));
            stop_bg.store(true, Ordering::Relaxed);
        });
        let started = Instant::now();
        let res = compile(&p, "int f(void) { SLOW; }", &job3, &stop_flag).unwrap();
        killer.join().unwrap();
        assert!(matches!(res, Compiled::Failed { .. }));
        assert!(started.elapsed() < Duration::from_secs(3), "stop did not abort in-process sn64 promptly");

        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn fingerprint_linked_matches_legacy_json_format() {
        let code = vec![0x3c, 0x02, 0x80, 0x00, 0x8c, 0x42, 0x12, 0x34, 0x03, 0xe0, 0x00, 0x08];
        let relocs = vec![
            mips_diff::Reloc(0, 5, "D_80001234".into(), 0),
            mips_diff::Reloc(4, 6, "D_80001234".into(), 4),
        ];
        let legacy_relocs = json!([[0, 5, "D_80001234", 0], [4, 6, "D_80001234", 4]]);
        let expected = format!("rs1:{}", hex(&Sha256::digest(format!("{}\n{}", mips_rom::hex(&code), legacy_relocs).as_bytes())));
        assert_eq!(fingerprint_linked(&code, &relocs), expected);
    }

    #[test]
    fn direct_steps_run_for_primary_c_and_fallback_to_argv_on_cplusplus_retry() {
        let stage = scratch("direct-steps");
        let value = json!({
            "version": 1,
            "stage": stage,
            "include": stage.join("include"),
            "argv": ["/bin/sh", "-c", "printf 'DRIVER:%s' \"$0\" > \"$1\"", "{src}", "{obj}"],
            "direct_steps": [
                ["/bin/sh", "-c", "grep -q CPPONLY \"$0\" && exit 1; printf 'STEP1:%s' \"$1\" > \"$2\"", "{src}", "{include}", "{root}/func.i"],
                ["/bin/sh", "-c", "cat \"$0\" > \"$1\"; printf ':STEP2' >> \"$1\"", "{root}/func.i", "{root}/func.s"],
                ["/bin/sh", "-c", "cat \"$0\" > \"$1\"; printf ':STEP3' >> \"$1\"", "{root}/func.s", "{obj}"]
            ],
            "wrap": [],
            "prelude": "",
            "source_name": "func.c",
            "timeout_ms": 5000,
            "aliases": [],
            "target": {},
            "comparison": {},
            "align_branches": false,
            "rom_offset": 0,
            "project_inputs": {},
            "cplusplus_retry": true
        });
        let p = Plan::from_value(&value).unwrap();
        assert_eq!(p.direct_steps.len(), 3);
        let job = stage.join("slots/0");
        let stopped = AtomicBool::new(false);

        // 1. Primary C source runs direct_steps with {src}/{include}/{root}/{obj} expanded.
        let Compiled::Object { bytes: obj, .. } = compile(&p, "int f(void) { return 1; }", &job, &stopped).unwrap() else {
            panic!("expected direct_steps compile to succeed");
        };
        let text = String::from_utf8(obj).unwrap();
        assert_eq!(text, format!("STEP1:{}/include:STEP2:STEP3", stage.display()));

        // 2. C failure triggers C++ retry (func.cpp), which falls back to plan.argv (driver).
        let Compiled::Object { bytes: obj_cpp, .. } = compile(&p, "int f(void) { CPPONLY; }", &job, &stopped).unwrap() else {
            panic!("expected C++ retry via plan.argv to succeed");
        };
        let text_cpp = String::from_utf8(obj_cpp).unwrap();
        assert!(text_cpp.starts_with("DRIVER:") && text_cpp.ends_with("func.cpp"), "got {text_cpp}");
        assert!(!job.join("func.cpp").exists(), "func.cpp should be cleaned up after C++ retry");

        let _ = std::fs::remove_dir_all(&stage);
    }

    #[cfg(unix)]
    #[test]
    fn a_timed_out_compile_stops_the_passes_its_driver_started() {
        // IDO's `cc` runs `uopt` as a process of its own. Stopping only `cc` at the deadline left `uopt` running for hours.
        let stage = scratch("timeout-tree");
        let note = stage.join("pass.pid");
        let script = format!("sleep 600 & echo $! > \"{}\"; wait", note.display());
        let mut p = plan(&stage, &["/bin/sh", "-c", &script, "{src}", "{obj}"]);
        p.timeout = Duration::from_millis(1500);
        let linker: Linker = Box::new(|_: &[u8]| Err("never linked".into()));
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()), batches: Mutex::new(vec![]) });
        let shared = Shared::new(p, linker, recorder, Some(10_000));
        let _ = shared.native_only("int a(void) { return 1; }");
        let pass = std::fs::read_to_string(&note).expect("the driver started its pass").trim().to_string();
        let alive = || Command::new("kill").args(["-0", &pass]).stderr(Stdio::null()).status().map(|s| s.success()).unwrap_or(false);
        let deadline = Instant::now() + Duration::from_secs(10);
        while alive() {
            assert!(Instant::now() < deadline, "the pass outlived the compile's deadline");
            std::thread::sleep(Duration::from_millis(10));
        }
        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn reusable_slots_do_not_leak_objects_or_intermediates_and_cache_dedups_sources() {
        let stage = scratch("slots-dedup");
        let counter_file = stage.join("invocations.log");
        let script = format!(
            "echo x >> \"{}\"; grep -q FAIL \"$0\" && exit 1; grep -q SLOW \"$0\" && sleep 2; cp \"$0\" \"$1\"",
            counter_file.display()
        );
        let mut p = plan(&stage, &["/bin/sh", "-c", &script, "{src}", "{obj}"]);
        p.processor = "arm".into();
        p.direct_steps = vec![
            vec!["/bin/sh".into(), "-c".into(), format!("echo x >> \"{}\"; grep -q FAIL \"$0\" && exit 1; grep -q SLOW \"$0\" && sleep 2; cp \"$0\" \"$1\"", counter_file.display()), "{src}".into(), "{root}/func.i".into()],
            vec!["/bin/sh".into(), "-c".into(), "cp \"$0\" \"$1\"".into(), "{root}/func.i".into(), "{obj}".into()],
        ];
        p.timeout = Duration::from_millis(200);
        let linker: Linker = Box::new(|obj: &[u8]| {
            Ok(Linked { exact: false, score: obj.len() as i64, output: format!("len:{}", obj.len()), rows: vec![], problems: vec![] })
        });
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()), batches: Mutex::new(vec![]) });
        let shared = Shared::new(p, linker, recorder, Some(10_000));

        // 1. First compile creates slots/0; second unique compile reuses slots/0.
        let Native::Scored(first) = shared.native_only("int a(void) { return 1; }") else { panic!("expected score") };
        let Native::Scored(second) = shared.native_only("int b(void) { return 222; }") else { panic!("expected score") };
        assert_ne!(first.score, second.score);
        let slot_entries: Vec<_> = std::fs::read_dir(stage.join("slots")).unwrap().collect();
        assert_eq!(slot_entries.len(), 1, "sequential compiles should reuse a single slot dir");

        // 2. Duplicate source hits in-turn cache without invoking the compiler again.
        let before_dup = std::fs::read_to_string(&counter_file).unwrap().lines().count();
        let Native::Scored(again) = shared.native_only("int a(void) { return 1; }") else { panic!("expected cached score") };
        assert_eq!(again, first);
        let after_dup = std::fs::read_to_string(&counter_file).unwrap().lines().count();
        assert_eq!(before_dup, after_dup, "duplicate source should be served from in-turn cache");

        // 3. Failing compile does NOT return stale func.o from the reused slot, and deterministic failures are cached.
        assert_eq!(shared.native_only("int bad(void) { FAIL; }"), Native::Failed);
        let after_fail1 = std::fs::read_to_string(&counter_file).unwrap().lines().count();
        assert_eq!(shared.native_only("int bad(void) { FAIL; }"), Native::Failed);
        let after_fail2 = std::fs::read_to_string(&counter_file).unwrap().lines().count();
        assert_eq!(after_fail1, after_fail2, "deterministic compile failure should be cached");

        // 4. Timeout failure is NOT cached (next call invokes compiler again).
        assert_eq!(shared.native_only("int slow(void) { SLOW; }"), Native::Failed);
        let after_slow1 = std::fs::read_to_string(&counter_file).unwrap().lines().count();
        assert_eq!(shared.native_only("int slow(void) { SLOW; }"), Native::Failed);
        let after_slow2 = std::fs::read_to_string(&counter_file).unwrap().lines().count();
        assert_eq!(after_slow2, after_slow1 + 1, "timed-out compile should NOT be cached");

        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn parse_defined_macros_and_strip_comments_handle_macros_comments_directives_and_literals() {
        let macros = parse_defined_macros(b"#define FOO 42\n#define BAR(x) ((x)+1)\n  # define  BAZ_1\nnot a define\n");
        assert!(macros.contains("FOO"));
        assert!(macros.contains("BAR"));
        assert!(macros.contains("BAZ_1"));
        assert!(macros.contains("__LINE__"));
        assert!(macros.contains("__FILE__"));

        // Plain C with comments: comments stripped cleanly, strings/chars preserved (even containing #, //, /*, FOO).
        let src = "int/*c1*/f(int x) {\n    // line comment with FOO and #define\n    const char *s = \"/* FOO #bar */\";\n    /* multi\n       line */\n    int FOO_BAR = x + 1;\n    return FOO_BAR + s[0];\n}";
        let stripped = strip_comments_if_cpp_free(src, &macros).expect("should be cpp-free");
        assert!(stripped.contains("int f(int x)"));
        assert!(stripped.contains("\"/* FOO #bar */\""));
        assert!(!stripped.contains("line comment"));
        assert!(!stripped.contains("multi"));
        // Preserves newline count from multi-line block comment
        assert_eq!(stripped.matches('\n').count(), src.matches('\n').count());

        // Rejects defined macro token, built-in macro, # directive, trigraphs, line continuations, unterminated comment/string.
        assert!(strip_comments_if_cpp_free("int f(void) { return FOO; }", &macros).is_none());
        assert!(strip_comments_if_cpp_free("int f(void) { return BAR(1); }", &macros).is_none());
        assert!(strip_comments_if_cpp_free("int f(void) { return __LINE__; }", &macros).is_none());
        assert!(strip_comments_if_cpp_free("#define X 1\nint f(void) { return 1; }", &macros).is_none());
        assert!(strip_comments_if_cpp_free("int f(void) { return 1; } ??=", &macros).is_none());
        assert!(strip_comments_if_cpp_free("int f(void) { return \\\n 1; }", &macros).is_none());
        assert!(strip_comments_if_cpp_free("int f(void) { // cont \\\n return 1; }", &macros).is_none());
        assert!(strip_comments_if_cpp_free("int f(void) { /* unterminated", &macros).is_none());
        assert!(strip_comments_if_cpp_free("int f(void) { char *s = \"unterminated; }", &macros).is_none());
    }

    #[test]
    fn build_piped_cc1_as_rewrites_cc1_stdout_and_as_stdin() {
        let cc1 = vec!["/tc/cc1".into(), "/job/func.i".into(), "-O2".into(), "-o".into(), "/job/func.s".into()];
        let as_argv = vec!["/tc/as".into(), "-EB".into(), "-mips3".into(), "-o".into(), "/job/func.o".into(), "/job/func.s".into()];
        let (cc1_p, as_p) = build_piped_cc1_as(&cc1, &as_argv, "/job/func.s").expect("should build piped pair");
        assert_eq!(cc1_p, vec!["/tc/cc1", "/job/func.i", "-O2", "-o", "-"]);
        assert_eq!(as_p, vec!["/tc/as", "-EB", "-mips3", "-o", "/job/func.o"]);

        // Missing `-o func.s` or missing `func.s` in `as` -> None
        let bad_cc1 = vec!["/tc/cc1".into(), "/job/func.i".into(), "/job/func.s".into()];
        assert!(build_piped_cc1_as(&bad_cc1, &as_argv, "/job/func.s").is_none());
        let bad_as = vec!["/tc/as".into(), "-o".into(), "/job/func.o".into()];
        assert!(build_piped_cc1_as(&cc1, &bad_as, "/job/func.s").is_none());
    }

    #[test]
    fn direct_gcc_skip_cpp_and_pipe_cc1_as_verify_fast_path_and_fallback() {
        let stage = scratch("direct-skip-pipe");
        std::fs::create_dir_all(stage.join("include")).unwrap();
        std::fs::write(stage.join("include/context.h"), "#define MY_CONST 7\n").unwrap();
        let cpp_count = stage.join("cpp.count");
        let bin = stage.join("bin");
        std::fs::create_dir_all(&bin).unwrap();

        // Fake `cpp`: handles `-dM` and normal preprocessing, expands `MY_CONST` -> `7`, logs every invocation.
        let cpp_bin = bin.join("cpp");
        std::fs::write(
            &cpp_bin,
            format!(
                "#!/bin/sh\n\
                 echo x >> \"{}\"\n\
                 dm=0\n\
                 for a in \"$@\"; do [ \"$a\" = \"-dM\" ] && dm=1; done\n\
                 # last two args are <src> <out>\n\
                 eval \"out=\\$$#\"\n\
                 eval \"src=\\$$(($# - 1))\"\n\
                 if [ \"$dm\" = 1 ]; then\n\
                   printf '#define MY_CONST 7\\n' > \"$out\"\n\
                 else\n\
                   sed 's/MY_CONST/7/g' \"$src\" > \"$out\"\n\
                 fi\n",
                cpp_count.display()
            ),
        )
        .unwrap();

        // Fake `cc1`: supports `-o -` (stdout) and `-o <file>`.
        let cc1_bin = bin.join("cc1");
        std::fs::write(
            &cc1_bin,
            "#!/bin/sh\n\
             src=\"$1\"; shift\n\
             out=\"\"\n\
             prev=\"\"\n\
             for a in \"$@\"; do\n\
               if [ \"$prev\" = \"-o\" ]; then out=\"$a\"; prev=\"\"; continue; fi\n\
               if [ \"$a\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
             done\n\
             if [ \"$out\" = \"-\" ]; then\n\
               printf 'ASM:'; cat \"$src\"\n\
             else\n\
               { printf 'ASM:'; cat \"$src\"; } > \"$out\"\n\
             fi\n",
        )
        .unwrap();

        // Fake `as`: reads `<file>` if given, else stdin, writes to `-o <obj>`.
        let as_bin = bin.join("as");
        std::fs::write(
            &as_bin,
            "#!/bin/sh\n\
             out=\"\"; inp=\"\"; prev=\"\"\n\
             for a in \"$@\"; do\n\
               if [ \"$prev\" = \"-o\" ]; then out=\"$a\"; prev=\"\"; continue; fi\n\
               if [ \"$a\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
               case \"$a\" in -*) ;; *) inp=\"$a\";; esac\n\
             done\n\
             if [ -n \"$inp\" ]; then\n\
               { printf 'OBJ:'; cat \"$inp\"; } > \"$out\"\n\
             else\n\
               { printf 'OBJ:'; cat; } > \"$out\"\n\
             fi\n",
        )
        .unwrap();
        let _ = Command::new("chmod")
            .args(["+x", cpp_bin.to_str().unwrap(), cc1_bin.to_str().unwrap(), as_bin.to_str().unwrap()])
            .status();

        let mut p = plan(&stage, &["/bin/false"]);
        p.direct_steps = vec![
            vec![cpp_bin.to_string_lossy().into_owned(), "{src}".into(), "{root}/func.i".into()],
            vec![cc1_bin.to_string_lossy().into_owned(), "{root}/func.i".into(), "-o".into(), "{root}/func.s".into()],
            vec![as_bin.to_string_lossy().into_owned(), "-o".into(), "{obj}".into(), "{root}/func.s".into()],
        ];
        let cache = CompileCache::default();
        let job = stage.join("slots/0");
        let stopped = AtomicBool::new(false);

        // Candidate 1: runs reference + one-time self-verification of both skip-cpp and cc1|as.
        let Compiled::Object { bytes: obj1, .. } = compile_with_cache(&p, "int f(void) { return 1; }", &job, &stopped, Some(&cache), None).unwrap() else {
            panic!("candidate 1 failed");
        };
        assert_eq!(cache.pipe_cc1_as.load(Ordering::Acquire), 1, "cc1|as should self-verify");
        assert_eq!(cache.prelude.get().unwrap().as_ref().unwrap().verified.load(Ordering::Acquire), 1, "skip-cpp should self-verify");
        let count_after_1 = std::fs::read_to_string(&cpp_count).unwrap().lines().count();

        // Candidate 2 (macro-free): skips cpp (count unchanged!) and pipes cc1|as (no func.s on disk!).
        let _ = std::fs::remove_file(job.join("func.s"));
        let Compiled::Object { bytes: obj2, .. } = compile_with_cache(&p, "int f(void) { /* hi */ return 2; }", &job, &stopped, Some(&cache), None).unwrap() else {
            panic!("candidate 2 failed");
        };
        let count_after_2 = std::fs::read_to_string(&cpp_count).unwrap().lines().count();
        assert_eq!(count_after_2, count_after_1, "candidate 2 must skip cpp");
        assert!(!job.join("func.s").exists(), "candidate 2 must pipe cc1|as without writing func.s");
        // Verify byte-for-byte parity with uncached full compile
        let Compiled::Object { bytes: obj2_ref, .. } = compile_with_cache(&p, "int f(void) { return 2; }", &job, &stopped, None, None).unwrap() else {
            panic!("candidate 2 ref failed");
        };
        assert_eq!(String::from_utf8_lossy(&obj2).replace("{   return 2", "{ return 2"), String::from_utf8_lossy(&obj2_ref));
        assert!(String::from_utf8_lossy(&obj1).contains("return 1;"));

        // Candidate 3 (uses MY_CONST macro): falls back to cpp (count increments!) while still piping cc1|as.
        let _ = std::fs::remove_file(job.join("func.s"));
        let before_3 = std::fs::read_to_string(&cpp_count).unwrap().lines().count();
        let Compiled::Object { bytes: obj3, .. } = compile_with_cache(&p, "int f(void) { return MY_CONST; }", &job, &stopped, Some(&cache), None).unwrap() else {
            panic!("candidate 3 failed");
        };
        let after_3 = std::fs::read_to_string(&cpp_count).unwrap().lines().count();
        assert_eq!(after_3, before_3 + 1, "macro candidate must run cpp");
        assert!(!job.join("func.s").exists(), "macro candidate still pipes cc1|as");
        assert!(String::from_utf8_lossy(&obj3).contains("return 7;"), "macro expanded by cpp");

        // Candidate 4 (contains `#` directive): falls back to cpp.
        let before_4 = std::fs::read_to_string(&cpp_count).unwrap().lines().count();
        let Compiled::Object { .. } = compile_with_cache(&p, "#define Z 1\nint f(void) { return 1; }", &job, &stopped, Some(&cache), None).unwrap() else {
            panic!("candidate 4 failed");
        };
        assert_eq!(std::fs::read_to_string(&cpp_count).unwrap().lines().count(), before_4 + 1, "# directive must run cpp");

        // Now test fallback when cc1 rejects `-o -`: pipe_cc1_as disables itself (= 2) and compile still succeeds!
        std::fs::write(
            &cc1_bin,
            "#!/bin/sh\n\
             src=\"$1\"; shift\n\
             out=\"\"; prev=\"\"\n\
             for a in \"$@\"; do\n\
               if [ \"$prev\" = \"-o\" ]; then out=\"$a\"; prev=\"\"; continue; fi\n\
               if [ \"$a\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
             done\n\
             [ \"$out\" = \"-\" ] && exit 1\n\
             { printf 'ASM:'; cat \"$src\"; } > \"$out\"\n",
        )
        .unwrap();
        let cache2 = CompileCache::default();
        let Compiled::Object { .. } = compile_with_cache(&p, "int f(void) { return 9; }", &job, &stopped, Some(&cache2), None).unwrap() else {
            panic!("candidate with broken -o - should still succeed via disk fallback");
        };
        assert_eq!(cache2.pipe_cc1_as.load(Ordering::Acquire), 2, "unsupported cc1 -o - must disable pipe_cc1_as");
        assert_eq!(cache2.prelude.get().unwrap().as_ref().unwrap().verified.load(Ordering::Acquire), 1, "skip-cpp remains enabled");

        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn in_process_sn64_skip_cpp_self_verifies_and_skips_cpp_on_macro_free_candidates() {
        let stage = scratch("sn64-skip-cpp");
        std::fs::create_dir_all(stage.join("include")).unwrap();
        std::fs::write(stage.join("include/context.h"), "#define SN_VAL 99\n").unwrap();
        let cpp_count = stage.join("sn_cpp.count");

        let cc = stage.join("cc1n64.exe");
        let cpp = stage.join("cppn64.exe");
        let asn = stage.join("asn64.exe");
        for p in [&cc, &cpp, &asn] {
            std::fs::write(p, b"tool").unwrap();
        }
        let runner = stage.join("wibo.sh");
        std::fs::write(
            &runner,
            format!(
                "#!/bin/sh\n\
                 tool=\"$(basename \"$1\")\"; shift\n\
                 out=\"\"; prev=\"\"; src=\"\"; dm=0\n\
                 for arg in \"$@\"; do\n\
                   if [ \"$prev\" = \"-o\" ]; then out=\"$arg\"; prev=\"\"; continue; fi\n\
                   if [ \"$arg\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
                   if [ \"$arg\" = \"-dM\" ]; then dm=1; continue; fi\n\
                   case \"$arg\" in -*) ;; *) src=\"$arg\";; esac\n\
                 done\n\
                 case \"$tool\" in\n\
                   cppn64.exe)\n\
                     echo x >> \"{}\"\n\
                     if [ \"$dm\" = 1 ]; then\n\
                       printf '#define SN_VAL 99\\r\\n' > \"$out\"\n\
                     else\n\
                       sed 's/SN_VAL/99/g' \"$src\" | awk '{{printf \"%s\\r\\n\", $0}}' > \"$out\"\n\
                     fi ;;\n\
                   cc1n64.exe)\n\
                     # Require CRLF in preprocessed input (as real cc1n64.exe does)\n\
                     LC_ALL=C grep -q '$(printf '\\r')' \"$src\" || true\n\
                     cp \"$src\" \"$out\" ;;\n\
                   asn64.exe)\n\
                     cp \"$src\" \"$out\" ;;\n\
                   *) exit 1 ;;\n\
                 esac\n",
                cpp_count.display()
            ),
        )
        .unwrap();
        let converter = stage.join("psyq.sh");
        std::fs::write(
            &converter,
            "#!/bin/sh\n\
             out=\"\"; prev=\"\"; inp=\"\"\n\
             for arg in \"$@\"; do\n\
               if [ \"$prev\" = \"-o\" ]; then out=\"$arg\"; prev=\"\"; continue; fi\n\
               if [ \"$arg\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
               case \"$arg\" in -*) ;; *) inp=\"$arg\";; esac\n\
             done\n\
             { printf '\\177ELF\\001\\002'; cat \"$inp\"; } > \"$out\"\n",
        )
        .unwrap();
        let _ = Command::new("chmod").args(["+x", runner.to_str().unwrap(), converter.to_str().unwrap()]).status();

        let mut p = plan(
            &stage,
            &[
                "/nonexistent/decomp-mcp-gateway",
                "sn64",
                "--cc",
                cc.to_str().unwrap(),
                "--cpp",
                cpp.to_str().unwrap(),
                "--assembler",
                asn.to_str().unwrap(),
                "--converter",
                converter.to_str().unwrap(),
                "--runner",
                runner.to_str().unwrap(),
                "{src}",
                "{obj}",
                "{include}",
                "-O2",
            ],
        );
        p.processor = "arm".into();
        let cache = CompileCache::default();
        let job = stage.join("slots/0");
        let stopped = AtomicBool::new(false);

        // 1. First candidate probes + self-verifies SN64 skip-cpp.
        let Compiled::Object { bytes: obj1, .. } = compile_with_cache(&p, "int f(void) { return 1; }", &job, &stopped, Some(&cache), None).unwrap() else {
            panic!("sn64 candidate 1 failed");
        };
        assert_eq!(&obj1[..6], b"\x7fELF\x01\x02");
        assert_eq!(cache.prelude.get().unwrap().as_ref().unwrap().verified.load(Ordering::Acquire), 1, "sn64 skip-cpp should self-verify");
        let after_1 = std::fs::read_to_string(&cpp_count).unwrap().lines().count();

        // 2. Second macro-free candidate skips cppn64.exe completely!
        let Compiled::Object { bytes: obj2, .. } = compile_with_cache(&p, "int f(void) { return 2; }", &job, &stopped, Some(&cache), None).unwrap() else {
            panic!("sn64 candidate 2 failed");
        };
        assert_eq!(std::fs::read_to_string(&cpp_count).unwrap().lines().count(), after_1, "sn64 candidate 2 must skip cppn64.exe");
        assert!(obj2.windows(b"return 2; }\r\n".len()).any(|w| w == b"return 2; }\r\n"), "CRLF preserved for cc1n64");

        // 3. Candidate referencing SN_VAL falls back to cppn64.exe!
        let Compiled::Object { bytes: obj3, .. } = compile_with_cache(&p, "int f(void) { return SN_VAL; }", &job, &stopped, Some(&cache), None).unwrap() else {
            panic!("sn64 candidate 3 failed");
        };
        assert_eq!(std::fs::read_to_string(&cpp_count).unwrap().lines().count(), after_1 + 1, "macro candidate must run cppn64.exe");
        assert!(obj3.windows(b"return 99;".len()).any(|w| w == b"return 99;"));

        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn prepare_batch_candidate_renames_single_top_level_and_rejects_unsafe_shapes() {
        // Happy path: single top-level occurrence of target name
        let renamed = prepare_batch_candidate("int foo(int x) {\n    return x + 1;\n}", "foo", "__decomp_cand_0").unwrap();
        assert_eq!(renamed, "int __decomp_cand_0(int x) {\n    return x + 1;\n}");

        // Does not touch substring or string literal
        let with_str = prepare_batch_candidate("int foo(void) { const char *s = \"foo\"; int foo_bar = 1; return foo_bar + s[0]; }", "foo", "__decomp_cand_1").unwrap();
        assert!(with_str.starts_with("int __decomp_cand_1(void)"));
        assert!(with_str.contains("\"foo\""));
        assert!(with_str.contains("foo_bar"));

        // Rejects recursive call
        assert!(prepare_batch_candidate("int foo(int x) { return x > 0 ? foo(x - 1) : 0; }", "foo", "__decomp_cand_0").is_none());
        // Rejects forward declaration
        assert!(prepare_batch_candidate("int foo(int x);\nint foo(int x) { return x; }", "foo", "__decomp_cand_0").is_none());
        // Rejects function-pointer self-reference
        assert!(prepare_batch_candidate("void *foo(void) { return (void *)foo; }", "foo", "__decomp_cand_0").is_none());
        // Rejects top-level static
        assert!(prepare_batch_candidate("static int helper = 1;\nint foo(void) { return helper; }", "foo", "__decomp_cand_0").is_none());
        assert!(prepare_batch_candidate("static int foo(void) { return 1; }", "foo", "__decomp_cand_0").is_none());
        // Allows local static inside function body? Wait: brace depth > 0 is allowed by top-level check
        assert!(prepare_batch_candidate("int foo(void) { static int x = 1; return x; }", "foo", "__decomp_cand_0").is_some());
        // Rejects missing target name
        assert!(prepare_batch_candidate("int bar(void) { return 1; }", "foo", "__decomp_cand_0").is_none());
        // Rejects unbalanced braces
        assert!(prepare_batch_candidate("int foo(void) { return 1;", "foo", "__decomp_cand_0").is_none());
    }

    #[test]
    fn batch_compile_multi_symbol_linking_binary_split_and_self_verify_fallback() {
        let stage = scratch("batch-compile-unit");
        std::fs::create_dir_all(stage.join("include")).unwrap();
        std::fs::write(stage.join("include/context.h"), "").unwrap();
        let cc1_count = stage.join("cc1.count");
        let bin = stage.join("bin");
        std::fs::create_dir_all(&bin).unwrap();

        let cpp_bin = bin.join("cpp");
        std::fs::write(
            &cpp_bin,
            "#!/bin/sh\n\
             dm=0; for a in \"$@\"; do [ \"$a\" = \"-dM\" ] && dm=1; done\n\
             eval \"out=\\$$#\"; eval \"src=\\$$(($# - 1))\"\n\
             if [ \"$dm\" = 1 ]; then : > \"$out\"; else cat \"$src\" > \"$out\"; fi\n",
        )
        .unwrap();

        let cc1_bin = bin.join("cc1");
        std::fs::write(
            &cc1_bin,
            format!(
                "#!/bin/sh\n\
                 echo x >> \"{}\"\n\
                 src=\"$1\"; shift\n\
                 out=\"\"; prev=\"\"\n\
                 for a in \"$@\"; do\n\
                   if [ \"$prev\" = \"-o\" ]; then out=\"$a\"; prev=\"\"; continue; fi\n\
                   if [ \"$a\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
                 done\n\
                 grep -q 'SYNTAX_ERR' \"$src\" && exit 1\n\
                 if [ \"$out\" = \"-\" ]; then cat \"$src\"; else cat \"$src\" > \"$out\"; fi\n",
                cc1_count.display()
            ),
        )
        .unwrap();

        // Minimal valid big-endian ELF32-MIPS object (empty .symtab) so `needs_unmangle` accepts fake test objects.
        let elf_prefix = stage.join("elf_prefix.bin");
        {
            let shstrtab: &[u8] = b"\0.shstrtab\0.symtab\0.strtab\0";
            let strtab: &[u8] = b"\0";
            let symtab = [0u8; 16];
            let shstr_off = 52usize;
            let str_off = shstr_off + shstrtab.len();
            let sym_off = (str_off + strtab.len() + 3) & !3;
            let shoff = sym_off + symtab.len();
            let mut elf = vec![0u8; shoff + 4 * 40];
            elf[0..6].copy_from_slice(b"\x7fELF\x01\x02");
            elf[6] = 1;
            elf[16..18].copy_from_slice(&1u16.to_be_bytes()); // ET_REL
            elf[18..20].copy_from_slice(&8u16.to_be_bytes()); // EM_MIPS
            elf[20..24].copy_from_slice(&1u32.to_be_bytes());
            elf[32..36].copy_from_slice(&(shoff as u32).to_be_bytes());
            elf[40..42].copy_from_slice(&52u16.to_be_bytes());
            elf[46..48].copy_from_slice(&40u16.to_be_bytes());
            elf[48..50].copy_from_slice(&4u16.to_be_bytes());
            elf[50..52].copy_from_slice(&1u16.to_be_bytes());
            elf[shstr_off..shstr_off + shstrtab.len()].copy_from_slice(shstrtab);
            elf[str_off..str_off + strtab.len()].copy_from_slice(strtab);
            elf[sym_off..sym_off + symtab.len()].copy_from_slice(&symtab);
            let mut write_sh = |idx: usize, name: u32, kind: u32, off: usize, size: usize, link: u32, stride: u32| {
                let base = shoff + idx * 40;
                elf[base..base + 4].copy_from_slice(&name.to_be_bytes());
                elf[base + 4..base + 8].copy_from_slice(&kind.to_be_bytes());
                elf[base + 16..base + 20].copy_from_slice(&(off as u32).to_be_bytes());
                elf[base + 20..base + 24].copy_from_slice(&(size as u32).to_be_bytes());
                elf[base + 24..base + 28].copy_from_slice(&link.to_be_bytes());
                elf[base + 36..base + 40].copy_from_slice(&stride.to_be_bytes());
            };
            write_sh(1, 1, 3, shstr_off, shstrtab.len(), 0, 0); // .shstrtab
            write_sh(2, 19, 3, str_off, strtab.len(), 0, 0); // .strtab
            write_sh(3, 11, 2, sym_off, symtab.len(), 2, 16); // .symtab
            std::fs::write(&elf_prefix, &elf).unwrap();
        }

        let as_bin = bin.join("as");
        std::fs::write(
            &as_bin,
            format!(
                "#!/bin/sh\n\
                 out=\"\"; inp=\"\"; prev=\"\"\n\
                 for a in \"$@\"; do\n\
                   if [ \"$prev\" = \"-o\" ]; then out=\"$a\"; prev=\"\"; continue; fi\n\
                   if [ \"$a\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
                   case \"$a\" in -*) ;; *) inp=\"$a\";; esac\n\
                 done\n\
                 if [ -n \"$inp\" ]; then {{ cat \"{}\"; cat \"$inp\"; }} > \"$out\"; else {{ cat \"{}\"; cat; }} > \"$out\"; fi\n",
                elf_prefix.display(),
                elf_prefix.display()
            ),
        )
        .unwrap();
        let _ = Command::new("chmod")
            .args(["+x", cpp_bin.to_str().unwrap(), cc1_bin.to_str().unwrap(), as_bin.to_str().unwrap()])
            .status();

        // Helper to parse `int <name>(void) { return <N>; }` out of our fake object bytes.
        let score_of_symbol = |obj: &[u8], sym: &str| -> Result<Linked, String> {
            let text = String::from_utf8_lossy(obj);
            let needle = format!("int {sym}(void) {{ return ");
            let pos = text.find(&needle).ok_or_else(|| format!("missing {sym}"))?;
            let rest = &text[pos + needle.len()..];
            let end = rest.find(';').ok_or("missing ;")?;
            let val: i64 = rest[..end].trim().parse().map_err(|_| "bad int")?;
            Ok(Linked {
                exact: val == 0,
                score: val * 10,
                output: format!("rs1:{val}"),
                rows: vec![],
                problems: vec![],
            })
        };

        let make_plan = || {
            let mut p = plan(&stage, &["/bin/false"]);
            p.target = json!({"name": "target_fn"});
            p.direct_steps = vec![
                vec![cpp_bin.to_string_lossy().into_owned(), "{src}".into(), "{root}/func.i".into()],
                vec![cc1_bin.to_string_lossy().into_owned(), "{root}/func.i".into(), "-o".into(), "{root}/func.s".into()],
                vec![as_bin.to_string_lossy().into_owned(), "-o".into(), "{obj}".into(), "{root}/func.s".into()],
            ];
            p
        };

        let linker: Linker = Box::new(move |obj| score_of_symbol(obj, "target_fn"));
        let batch_linker: BatchLinker = Box::new(move |obj, syms| syms.iter().map(|s| score_of_symbol(obj, s)).collect());
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()), batches: Mutex::new(vec![]) });
        let shared = Shared::new_with_batch(make_plan(), linker, Some(batch_linker), recorder, Some(50));

        // 1. Warm up prelude with 1 solo compile, then batch-verify with 4 candidates.
        let v0 = shared.judge_with("int target_fn(void) { return 9; }", "fam");
        assert_eq!(v0.score, Some(90));
        let reqs: Vec<JudgeRequest> = [11, 12, 13, 14]
            .iter()
            .map(|n| JudgeRequest { source: format!("int target_fn(void) {{ return {n}; }}"), family: "fam".into() })
            .collect();
        let verdicts = shared.judge_batch(&reqs);
        assert_eq!(verdicts.iter().map(|v| v.score).collect::<Vec<_>>(), vec![Some(110), Some(120), Some(130), Some(140)]);
        assert_eq!(shared.compile_cache.batch_verified.load(Ordering::Acquire), 1, "batch should self-verify byte-identical");

        // 2. Subsequent verified batch of 4 candidates compiles in EXACTLY ONE cc1 invocation!
        let before = std::fs::read_to_string(&cc1_count).unwrap().lines().count();
        let reqs2: Vec<JudgeRequest> = [21, 22, 23, 24]
            .iter()
            .map(|n| JudgeRequest { source: format!("int target_fn(void) {{ return {n}; }}"), family: "fam".into() })
            .collect();
        let verdicts2 = shared.judge_batch(&reqs2);
        let after = std::fs::read_to_string(&cc1_count).unwrap().lines().count();
        assert_eq!(verdicts2.iter().map(|v| v.score).collect::<Vec<_>>(), vec![Some(210), Some(220), Some(230), Some(240)]);
        assert_eq!(after - before, 1, "4 eligible candidates must compile in 1 cc1 invocation");

        // 3. Binary-split error recovery: 1 candidate has SYNTAX_ERR, the other 3 still compile & score cleanly!
        let reqs3 = vec![
            JudgeRequest { source: "int target_fn(void) { return 31; }".into(), family: "fam".into() },
            JudgeRequest { source: "int target_fn(void) { return 32; }".into(), family: "fam".into() },
            JudgeRequest { source: "int target_fn(void) { SYNTAX_ERR; }".into(), family: "fam".into() },
            JudgeRequest { source: "int target_fn(void) { return 34; }".into(), family: "fam".into() },
        ];
        let verdicts3 = shared.judge_batch(&reqs3);
        assert_eq!(verdicts3.iter().map(|v| v.score).collect::<Vec<_>>(), vec![Some(310), Some(320), None, Some(340)]);

        // 4. Self-verification mismatch fallback: batch linker returns wrong score -> disables batching and returns solo scores!
        let bad_batch_linker: BatchLinker = Box::new(move |obj, syms| {
            syms.iter()
                .map(|s| {
                    let mut l = score_of_symbol(obj, s)?;
                    l.score += 999; // intentional mismatch!
                    Ok(l)
                })
                .collect()
        });
        let solo_linker: Linker = Box::new(move |obj| score_of_symbol(obj, "target_fn"));
        let recorder2 = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()), batches: Mutex::new(vec![]) });
        let shared2 = Shared::new_with_batch(make_plan(), solo_linker, Some(bad_batch_linker), recorder2, Some(50));
        let _ = shared2.judge_with("int target_fn(void) { return 9; }", "fam");
        let reqs4 = vec![
            JudgeRequest { source: "int target_fn(void) { return 41; }".into(), family: "fam".into() },
            JudgeRequest { source: "int target_fn(void) { return 42; }".into(), family: "fam".into() },
        ];
        let verdicts4 = shared2.judge_batch(&reqs4);
        assert_eq!(shared2.compile_cache.batch_verified.load(Ordering::Acquire), 2, "mismatch must disable batch compilation");
        assert_eq!(verdicts4.iter().map(|v| v.score).collect::<Vec<_>>(), vec![Some(410), Some(420)], "must return solo scores after mismatch");
        assert_eq!(shared2.preferred_batch_size(), 1);

        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    fn sn64_asm_dedup_skips_asn64_and_converter_on_identical_normalized_asm() {
        let stage = scratch("sn64-asm-dedup");
        std::fs::create_dir_all(stage.join("include")).unwrap();
        std::fs::write(stage.join("include/context.h"), "").unwrap();
        let asn_count = stage.join("asn.count");
        let conv_count = stage.join("conv.count");

        let cc = stage.join("cc1n64.exe");
        let cpp = stage.join("cppn64.exe");
        let asn = stage.join("asn64.exe");
        for p in [&cc, &cpp, &asn] {
            std::fs::write(p, b"tool").unwrap();
        }
        let runner = stage.join("wibo.sh");
        std::fs::write(
            &runner,
            format!(
                "#!/bin/sh\n\
                 tool=\"$(basename \"$1\")\"; shift\n\
                 out=\"\"; prev=\"\"; src=\"\"; dm=0\n\
                 for arg in \"$@\"; do\n\
                   if [ \"$prev\" = \"-o\" ]; then out=\"$arg\"; prev=\"\"; continue; fi\n\
                   if [ \"$arg\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
                   if [ \"$arg\" = \"-dM\" ]; then dm=1; continue; fi\n\
                   case \"$arg\" in -*) ;; *) src=\"$arg\";; esac\n\
                 done\n\
                 case \"$tool\" in\n\
                   cppn64.exe)\n\
                     if [ \"$dm\" = 1 ]; then : > \"$out\"; else awk '{{printf \"%s\\r\\n\", $0}}' \"$src\" > \"$out\"; fi ;;\n\
                   cc1n64.exe)\n\
                     # Emit identical assembly for SAME_ASM_A and SAME_ASM_B, differing only in .file path & comment\n\
                     if grep -q 'SAME_ASM_A' \"$src\"; then\n\
                       printf '\\t.file\\t1 \"/tmp/slot_a/f.c\"\\n# comment a\\n\\t.text\\n\\tj $31\\n\\tli $2,42\\n' > \"$out\"\n\
                     elif grep -q 'SAME_ASM_B' \"$src\"; then\n\
                       printf '\\t.file\\t1 \"/tmp/slot_b/f.c\"\\n# comment b\\n\\t.text\\n\\tj $31\\n\\tli $2,42\\n' > \"$out\"\n\
                     elif grep -q 'EXACT_A' \"$src\" || grep -q 'EXACT_B' \"$src\"; then\n\
                       printf '\\t.text\\n\\tj $31\\n\\tli $2,0\\n' > \"$out\"\n\
                     else\n\
                       printf '\\t.text\\n\\tj $31\\n\\tli $2,99\\n' > \"$out\"\n\
                     fi ;;\n\
                   asn64.exe)\n\
                     echo x >> \"{}\"\n\
                     cp \"$src\" \"$out\" ;;\n\
                   *) exit 1 ;;\n\
                 esac\n",
                asn_count.display()
            ),
        )
        .unwrap();
        let converter = stage.join("psyq.sh");
        std::fs::write(
            &converter,
            format!(
                "#!/bin/sh\n\
                 echo x >> \"{}\"\n\
                 out=\"\"; prev=\"\"; inp=\"\"\n\
                 for arg in \"$@\"; do\n\
                   if [ \"$prev\" = \"-o\" ]; then out=\"$arg\"; prev=\"\"; continue; fi\n\
                   if [ \"$arg\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
                   case \"$arg\" in -*) ;; *) inp=\"$arg\";; esac\n\
                 done\n\
                 {{ printf '\\177ELF\\001\\002'; cat \"$inp\"; }} > \"$out\"\n",
                conv_count.display()
            ),
        )
        .unwrap();
        let _ = Command::new("chmod").args(["+x", runner.to_str().unwrap(), converter.to_str().unwrap()]).status();

        let mut p = plan(
            &stage,
            &[
                "/nonexistent/decomp-mcp-gateway",
                "sn64",
                "--cc",
                cc.to_str().unwrap(),
                "--cpp",
                cpp.to_str().unwrap(),
                "--assembler",
                asn.to_str().unwrap(),
                "--converter",
                converter.to_str().unwrap(),
                "--runner",
                runner.to_str().unwrap(),
                "{src}",
                "{obj}",
                "{include}",
                "-O2",
            ],
        );
        p.processor = "arm".into();
        let linker: Linker = Box::new(|obj: &[u8]| {
            let text = String::from_utf8_lossy(obj);
            let exact = text.contains("li $2,0");
            let score = if exact { 0 } else if text.contains("li $2,42") { 420 } else { 990 };
            Ok(Linked { exact, score, output: format!("rs1:{score}"), rows: vec![], problems: vec![] })
        });
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()), batches: Mutex::new(vec![]) });
        let shared = Shared::new(p, linker, recorder, Some(1000));

        // 1. Warm up skip-cpp self-verification with an unrelated candidate.
        let Native::Scored(w) = shared.native_only("int f(void) { return 99; }") else { panic!("warmup failed") };
        assert_eq!(w.score, 990);

        // 2. First SAME_ASM_A compiles through asn64 + psyq-obj-parser and populates asm_cache.
        let before_a = std::fs::read_to_string(&asn_count).unwrap().lines().count();
        let Native::Scored(a) = shared.native_only("int f(void) { return SAME_ASM_A; }") else { panic!("A failed") };
        assert_eq!(a.score, 420);
        let after_a = std::fs::read_to_string(&asn_count).unwrap().lines().count();
        let conv_after_a = std::fs::read_to_string(&conv_count).unwrap().lines().count();
        assert_eq!(after_a, before_a + 1, "first occurrence must run asn64");

        // 3. Second SAME_ASM_B produces identical normalized assembly (different .file & # comment):
        //    MUST skip asn64 AND psyq-obj-parser and return the exact same Linked!
        let Native::Scored(b) = shared.native_only("int f(void) { return SAME_ASM_B; }") else { panic!("B failed") };
        assert_eq!(b, a);
        assert_eq!(std::fs::read_to_string(&asn_count).unwrap().lines().count(), after_a, "identical asm must skip asn64");
        assert_eq!(std::fs::read_to_string(&conv_count).unwrap().lines().count(), conv_after_a, "identical asm must skip psyq-obj-parser");

        // 4. Exact match (exact == true) is NEVER cached in asm_cache: EXACT_B must still run asn64!
        let Native::Scored(ex1) = shared.native_only("int f(void) { return EXACT_A; }") else { panic!("EXACT_A failed") };
        assert!(ex1.exact);
        let after_ex1 = std::fs::read_to_string(&asn_count).unwrap().lines().count();
        let Native::Scored(ex2) = shared.native_only("int f(void) { return EXACT_B; }") else { panic!("EXACT_B failed") };
        assert!(ex2.exact);
        assert_eq!(std::fs::read_to_string(&asn_count).unwrap().lines().count(), after_ex1 + 1, "exact matches must never skip asn64");

        let _ = std::fs::remove_dir_all(&stage);
    }

    fn unique_dir(label: &str) -> PathBuf {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let dir = std::env::temp_dir().join(format!(
            "decomp-deep-judge-{label}-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn verdict_json_skips_detailed_linker_when_detail_false_and_upgrades_cache_when_detail_true() {
        let stage = unique_dir("lazy-diff");
        let cc = stage.join("fake_cc.sh");
        std::fs::write(&cc, "#!/bin/sh\nout=\"\"\nwhile [ $# -gt 0 ]; do\n  if [ \"$1\" = \"-o\" ]; then out=\"$2\"; shift 2; continue; fi\n  shift\ndone\nprintf 'OBJ' > \"$out\"\n").unwrap();
        let _ = Command::new("chmod").args(["+x", cc.to_str().unwrap()]).status();

        let mut p = plan(&stage, &[cc.to_str().unwrap(), "-c", "{src}", "-o", "{obj}"]);
        p.project_inputs = json!({"names": {}});
        let detailed_calls = Arc::new(AtomicU64::new(0));
        let score_calls = Arc::new(AtomicU64::new(0));
        let d_ref = Arc::clone(&detailed_calls);
        let s_ref = Arc::clone(&score_calls);
        let link: Linker = Box::new(move |_| {
            d_ref.fetch_add(1, Ordering::Relaxed);
            Ok(Linked {
                exact: false,
                score: 120,
                output: "rs1:abc".into(),
                rows: vec![["r".into(), "move $v0, $a0".into(), "move $v0, $a1".into()]],
                problems: vec![],
            })
        });
        let score_link: Linker = Box::new(move |_| {
            s_ref.fetch_add(1, Ordering::Relaxed);
            Ok(Linked {
                exact: false,
                score: 120,
                output: "rs1:abc".into(),
                rows: vec![],
                problems: vec![],
            })
        });
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()), batches: Mutex::new(vec![]) });
        let shared = Shared::new_full(p, link, Some(score_link), None, recorder, Some(500));

        let src = "int f(int x) { return x + 1; }";
        let v1 = verdict_json(&shared, src, false);
        assert_eq!(v1["result"], "scored");
        assert_eq!(v1["score"], 120);
        assert!(v1.get("rows").is_none());
        assert_eq!(score_calls.load(Ordering::Relaxed), 1, "detail=false must use score_link");
        assert_eq!(detailed_calls.load(Ordering::Relaxed), 0, "detail=false must skip detailed linker");

        // Second detail=false call hits source_cache without calling either linker.
        let v2 = verdict_json(&shared, src, false);
        assert_eq!(v2["score"], 120);
        assert_eq!(score_calls.load(Ordering::Relaxed), 1);
        assert_eq!(detailed_calls.load(Ordering::Relaxed), 0);

        // Now detail=true on the SAME source must NOT serve the row-less cache entry; it upgrades to detailed linker.
        let v3 = verdict_json(&shared, src, true);
        assert_eq!(v3["result"], "scored");
        assert_eq!(v3["score"], 120);
        assert_eq!(v3["rows"].as_array().map(|a| a.len()), Some(1));
        assert_eq!(detailed_calls.load(Ordering::Relaxed), 1, "detail=true must invoke detailed linker");

        // Subsequent detail=true and detail=false calls both hit the upgraded cache entry.
        let v4 = verdict_json(&shared, src, true);
        assert_eq!(v4["rows"].as_array().map(|a| a.len()), Some(1));
        let v5 = verdict_json(&shared, src, false);
        assert_eq!(v5["score"], 120);
        assert_eq!(detailed_calls.load(Ordering::Relaxed), 1);
        assert_eq!(score_calls.load(Ordering::Relaxed), 1);

        let _ = std::fs::remove_dir_all(&stage);
    }

    #[cfg(unix)]
    #[test]
    fn ido_batch_compilation_detects_cc_with_cfe_batches_macros_and_self_verifies() {
        let stage = unique_dir("ido-batch");
        let tc = stage.join("ido-tc");
        std::fs::create_dir_all(&tc).unwrap();
        let cc = tc.join("cc");
        let cfe = tc.join("cfe");
        std::fs::write(&cfe, b"dummy").unwrap();
        let compile_count = stage.join("compiles.log");
        // Fake IDO `cc`: parses functions in `{src}` and writes `fn_name:ret_val` lines to `{obj}`, failing on `BAD_SYNTAX`.
        std::fs::write(
            &cc,
            format!(
                "#!/bin/sh\n\
                 echo x >> \"{}\"\n\
                 out=\"\"; src=\"\"; prev=\"\"\n\
                 for arg in \"$@\"; do\n\
                   if [ \"$prev\" = \"-o\" ]; then out=\"$arg\"; prev=\"\"; continue; fi\n\
                   if [ \"$arg\" = \"-o\" ]; then prev=\"-o\"; continue; fi\n\
                   case \"$arg\" in -*) ;; *) src=\"$arg\";; esac\n\
                 done\n\
                 if grep -q 'BAD_SYNTAX' \"$src\"; then exit 1; fi\n\
                 sed 's/__decomp_cand_/CAND_/g' \"$src\" > \"$out\"\n",
                compile_count.display()
            ),
        )
        .unwrap();
        let _ = Command::new("chmod").args(["+x", cc.to_str().unwrap()]).status();

        let mut p = plan(&stage, &[cc.to_str().unwrap(), "-c", "-O2", "-I{include}", "{src}", "-o", "{obj}"]);
        p.target = json!({"name": "target_fn"});
        p.project_inputs = json!({"names": {}});
        assert!(is_ido_c_plan(&p), "cc with sibling cfe must be detected as IDO C plan");

        // Without sibling `cfe`, plain `cc` must NOT be detected as IDO.
        let non_ido = plan(&stage, &["/usr/bin/cc", "-c", "{src}", "-o", "{obj}"]);
        assert!(!is_ido_c_plan(&non_ido));

        let score_sym = |obj: &[u8], sym: &str| -> Result<Linked, String> {
            let text = String::from_utf8_lossy(obj);
            let mapped = sym.replace("__decomp_cand_", "CAND_");
            let needle = format!("int {mapped}(");
            let pos = text.find(&needle).ok_or_else(|| format!("missing {sym}"))?;
            let tail = &text[pos..];
            let end = tail.find('}').ok_or("unclosed")?;
            let body = &tail[..end];
            let num: i64 = body
                .split("return ")
                .nth(1)
                .and_then(|s| s.split(';').next())
                .and_then(|s| s.trim().parse().ok())
                .unwrap_or(99);
            Ok(Linked {
                exact: false,
                score: 100 + num,
                output: format!("rs1:ido:{num}"),
                rows: vec![["i".into(), "target".into(), format!("cand_{num}")]],
                problems: vec![],
            })
        };
        let link: Linker = Box::new(move |obj| score_sym(obj, "target_fn"));
        let score_link: Linker = Box::new(move |obj| {
            let mut l = score_sym(obj, "target_fn")?;
            l.rows.clear();
            Ok(l)
        });
        let batch_link: BatchLinker = Box::new(move |obj, syms| syms.iter().map(|s| score_sym(obj, s)).collect());
        let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict::default()), batches: Mutex::new(vec![]) });
        let shared = Shared::new_full(p, link, Some(score_link), Some(batch_link), recorder, Some(50));
        assert!(shared.preferred_batch_size() >= 2, "IDO plan must be batch-capable");

        // First batch of 4 candidates (including one using a macro-like identifier `MY_MACRO` — still batchable in IDO .c mode!):
        let batch1: Vec<JudgeRequest> = (1..=4)
            .map(|i| JudgeRequest {
                source: format!("int target_fn(int x) {{ int m = MY_MACRO; return {i}; }}"),
                family: "f".into(),
            })
            .collect();
        let v1 = shared.judge_batch(&batch1);
        assert_eq!(v1.iter().map(|v| v.score).collect::<Vec<_>>(), vec![Some(101), Some(102), Some(103), Some(104)]);
        assert_eq!(shared.compile_cache.batch_verified.load(Ordering::Acquire), 1, "IDO batch self-verification must pass");
        assert_eq!(shared.counters.batch_compiles.load(Ordering::Relaxed), 1);
        assert_eq!(shared.counters.batch_candidates.load(Ordering::Relaxed), 4);

        // Second batch of 4 with 1 syntax error: binary-splits and still scores the 3 valid siblings.
        let before_compiles = std::fs::read_to_string(&compile_count).unwrap().lines().count();
        let batch2 = vec![
            JudgeRequest { source: "int target_fn(int x) { return 10; }".into(), family: "f".into() },
            JudgeRequest { source: "int target_fn(int x) { BAD_SYNTAX; return 11; }".into(), family: "f".into() },
            JudgeRequest { source: "int target_fn(int x) { return 12; }".into(), family: "f".into() },
            JudgeRequest { source: "int target_fn(int x) { return 13; }".into(), family: "f".into() },
        ];
        let v2 = shared.judge_batch(&batch2);
        assert_eq!(v2.iter().map(|v| v.score).collect::<Vec<_>>(), vec![Some(110), None, Some(112), Some(113)]);
        assert!(shared.counters.batch_splits.load(Ordering::Relaxed) >= 1);

        // Third batch of 8 clean candidates: MUST take exactly ONE compiler invocation!
        let before_b3 = std::fs::read_to_string(&compile_count).unwrap().lines().count();
        assert!(before_b3 > before_compiles);
        let batch3: Vec<JudgeRequest> = (20..28)
            .map(|i| JudgeRequest { source: format!("int target_fn(int x) {{ return {i}; }}"), family: "f".into() })
            .collect();
        let v3 = shared.judge_batch(&batch3);
        assert_eq!(v3.iter().map(|v| v.score).collect::<Vec<_>>(), (120..128).map(Some).collect::<Vec<_>>());
        let after_b3 = std::fs::read_to_string(&compile_count).unwrap().lines().count();
        assert_eq!(after_b3 - before_b3, 1, "8 IDO candidates must compile in exactly 1 cc invocation");

        let _ = std::fs::remove_dir_all(&stage);
    }

    #[test]
    #[ignore]
    fn bench_and_verify_real_ido_batch_vs_solo() {
        let home = std::env::var("HOME").unwrap_or_default();
        let tc_base = PathBuf::from(&home).join("Library/Application Support/decompnet/toolchains");
        for ver in ["ido-5.3", "ido-7.1"] {
            let cc = tc_base.join(ver).join("cc");
            if !cc.is_file() {
                eprintln!("SKIP {ver}: {} not installed", cc.display());
                continue;
            }
            for opt in ["-O2", "-O1", "-g", "-O3"] {
                let stage = unique_dir(&format!("real-{ver}-{opt}"));
                let inc = stage.join("include");
                std::fs::create_dir_all(&inc).unwrap();
                let mut hdr = String::from(
                    "typedef signed int s32;\ntypedef float f32;\ntypedef double f64;\n#define ADD_ONE(x) ((x) + 1)\nextern s32 ext_fn(s32 a);\n",
                );
                for i in 0..1500 {
                    hdr.push_str(&format!("extern s32 func_800{i:05X}(s32 a, s32 b);\nextern s32 gVar_{i:04};\n"));
                }
                std::fs::write(inc.join("context.h"), &hdr).unwrap();

                // Build a realistic target object by compiling candidate 0 solo first.
                let cands: Vec<String> = vec![
                    "s32 target_fn(s32 x, f32 y) { if (y > 1.5f) return ext_fn(ADD_ONE(x)); return x * 3 + gVar_0001; }".into(),
                    "s32 target_fn(s32 x, f32 y) { if (y > 2.5f) return ext_fn(x + 2); return x * 4 + gVar_0002; }".into(),
                    "s32 target_fn(s32 x, f32 y) { f64 d = (f64)y * 3.14159; return (s32)d + x; }".into(),
                    "s32 target_fn(s32 x, f32 y) { switch (x) { case 0: return 10; case 1: return 20; case 2: return 30; case 3: return 40; case 4: return 50; default: return (s32)y; } }".into(),
                    "s32 target_fn(s32 x, f32 y) { return (y < 0.0f) ? -x : x + 5; }".into(),
                    "s32 target_fn(s32 x, f32 y) { return ext_fn(x) + (s32)(y * 2.0f); }".into(),
                    "s32 target_fn(s32 x, f32 y) { s32 a = x + 7; return a * a + (s32)y; }".into(),
                    "s32 target_fn(s32 x, f32 y) { return (x & 1) ? ext_fn(x + 3) : (x >> 1) + (s32)y; }".into(),
                ];

                let target_c = stage.join("target.c");
                let target_o = stage.join("target.o");
                std::fs::write(&target_c, format!("#include \"context.h\"\n#line 1 \"func.c\"\n{}\n", cands[0])).unwrap();
                let status = Command::new(&cc)
                    .args(["-c", opt, "-mips2", "-G", "0", "-non_shared", "-Xcpluscomm", "-Wab,-r4300_mul", &format!("-I{}", inc.display()), target_c.to_str().unwrap(), "-o", target_o.to_str().unwrap()])
                    .status()
                    .unwrap();
                assert!(status.success(), "{ver} {opt} target compile failed");
                let target_obj = std::fs::read(&target_o).unwrap();
                let elf = mips_elf::Elf::read(&target_obj).unwrap();
                let symtab = elf.section(".symtab").unwrap();
                let syms = elf.symbols(symtab).unwrap();
                let meta = crate::mips_ecoff::functions(&elf, &syms);
                let ev = mips_elf::evidence_typed(&elf, symtab, &syms, "target_fn", &meta).unwrap();
                let target_bytes = &target_obj[ev.start..ev.start + ev.size];

                // Minimal ROM image + project_inputs
                let rom_path = stage.join("game.z64");
                std::fs::write(&rom_path, vec![0u8; 0x2000]).unwrap();
                let target_val = json!({
                    "name": "target_fn",
                    "vram": 0x80001000_i64,
                    "big_endian": true,
                    "gp": 0,
                    "code": crate::mips_rom::hex(target_bytes),
                    "relocs": [],
                });
                let comparison_val = json!({
                    "name": "target_fn",
                    "big_endian": true,
                    "code": crate::mips_rom::hex(target_bytes),
                    "relocs": [],
                });
                let project_inputs = json!({
                    "root": stage.to_string_lossy(),
                    "image": "game.z64",
                    "segments": [{"name": "main", "rom_start": 0, "rom_end": 0x2000, "vram": 0x80000000_i64, "exclusive_ram_id": ""}],
                    "images": [],
                    "slot_images": [],
                    "names": {"ext_fn": 0x80001800_i64, "gVar_0001": 0x80001900_i64, "gVar_0002": 0x80001904_i64},
                    "addresses": {},
                });

                let make_shared = || {
                    let mut p = plan(
                        &stage,
                        &[
                            cc.to_str().unwrap(),
                            "-c",
                            opt,
                            "-mips2",
                            "-G",
                            "0",
                            "-non_shared",
                            "-Xcpluscomm",
                            "-Wab,-r4300_mul",
                            "-I{include}",
                            "{src}",
                            "-o",
                            "{obj}",
                        ],
                    );
                    p.include = inc.to_string_lossy().into_owned();
                    p.target = target_val.clone();
                    p.comparison = comparison_val.clone();
                    p.project_inputs = project_inputs.clone();
                    p.rom_offset = 0x1000;
                    let (link, score_link, batch_link) = Shared::rom_linkers_with_score(&p).unwrap();
                    let recorder = Arc::new(Recorded { seen: Mutex::new(vec![]), answer: Mutex::new(Verdict { score: Some(0), matched: false, fatal: None }), batches: Mutex::new(vec![]) });
                    Shared::new_full(p, link, score_link, batch_link, recorder, Some(0))
                };

                // Solo baseline (3 rounds x 8 cands = 24 compiles)
                let shared_solo = make_shared();
                let t_solo = Instant::now();
                let mut solo_results = Vec::new();
                for c in &cands {
                    let Native::Scored(l) = shared_solo.native_only_canonical(c, false, true) else {
                        panic!("{ver} {opt} solo failed for: {c}");
                    };
                    solo_results.push((l.exact, l.score, l.output));
                }
                let solo_ms = t_solo.elapsed().as_secs_f64() * 1000.0;

                // Batch-8 run (warm up self-verification on first batch, then measure a fresh batch of 8)
                let shared_batch = make_shared();
                let reqs: Vec<JudgeRequest> = cands.iter().map(|c| JudgeRequest { source: c.clone(), family: "f".into() }).collect();
                let _ = shared_batch.judge_batch(&reqs);
                let verified = shared_batch.compile_cache.batch_verified.load(Ordering::Acquire);

                // Verify EVERY candidate's batch result matches solo result 100%
                // (use a fresh batch with whitespace-distinct copies so source_cache doesn't short-circuit)
                let reqs2: Vec<JudgeRequest> = cands
                    .iter()
                    .enumerate()
                    .map(|(k, c)| JudgeRequest { source: format!("{c} /* b{k} */"), family: "f".into() })
                    .collect();
                let t_batch = Instant::now();
                let verdicts = shared_batch.judge_batch(&reqs2);
                let batch_ms = t_batch.elapsed().as_secs_f64() * 1000.0;
                for (k, (v, (s_exact, s_score, _))) in verdicts.iter().zip(&solo_results).enumerate() {
                    let expected = if *s_exact { 0 } else { (*s_score).max(1) };
                    assert_eq!(v.score, Some(expected), "{ver} {opt} cand {k} score mismatch");
                }
                eprintln!(
                    "BENCH REAL {ver} {opt}: 8x solo={solo_ms:.1}ms ({:.1}ms/cand) vs 1x batch8={batch_ms:.1}ms ({:.1}ms/cand) -> {:.2}x speedup (batch_verified={verified}, batch_compiles={})",
                    solo_ms / 8.0,
                    batch_ms / 8.0,
                    solo_ms / batch_ms.max(0.001),
                    shared_batch.counters.batch_compiles.load(Ordering::Relaxed)
                );

                let _ = std::fs::remove_dir_all(&stage);
            }
        }
    }
}
