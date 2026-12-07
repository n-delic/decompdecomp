//! The native objdiff judge: PROJECT-mode (fork) functions, judged as the app's `ForkEngine._attempt` judges them but in a private
//! folder and in parallel (docs/RUST_OBJDIFF_JUDGE.md).
//!
//! The plan (`app/deep_objdiff_plan.py`) carries the unit's compile command with `{src}` and `{obj}` in it, the unit's file text with
//! the byte span of the function's current definition, the target object, the pinned objdiff's path and options, and the functions
//! of the unit that matched before and must keep matching. A candidate is spliced into the file text in place of the definition,
//! compiled (deep_judge.rs `compile_as`, which writes it next to the real source under a private name), and the object is compared
//! here: `objdiff-cli diff` exactly as `ForkProject.diff` runs it, its JSON read as `objdiff._diff` reads it.
//!
//! Anything this cannot decide as Python does is declined (an `Err`), and the app's judge judges that candidate.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

use regex::Regex;
use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::deep_judge::{Linked, Linker, Plan};

/// The plan's `objdiff` block.
#[derive(Debug, Clone)]
pub struct ObjdiffPlan {
    /// The project root: the working directory of the compile and of objdiff, as `ForkProject.run` and `objdiff.diff` use.
    pub cwd: PathBuf,
    /// The compile's own working directory when it is not `cwd`: a nested candidate unit is built by make in its sub-project
    /// (`make -C game ...`), so its commands name files from there.
    pub compile_dir: Option<PathBuf>,
    /// The folder of the unit's real source file, where a candidate is written (relative `#include "x.h"` resolves as for the real file).
    pub source_dir: PathBuf,
    /// The source as the unit's compile command names it (`src/game.c`): the first line of a candidate file is `#line 1 "<this>"`.
    pub source_token: String,
    pub extension: String,
    pub before: String,
    pub start: usize,
    pub end: usize,
    /// Where the comment right above the current definition starts (`csource.comment_above`): a candidate whose code starts with a
    /// comment replaces it, as `ForkEngine._place` does (`None`: `start`).
    pub comment_start: Option<usize>,
    pub function_names: Vec<String>,
    pub target: PathBuf,
    pub exe: PathBuf,
    pub options: Vec<String>,
    pub symbol: String,
    pub n_insns: i64,
    pub protected: Vec<String>,
    /// The commands the unit's compile runs after the compiler (`&& strip x.o`, `&& python3 set_o32abi_bit.py x.o`, cc1 and as after
    /// cpp), with `{obj}` in them for the private object and its intermediate files: run in order, in `cwd`, after the first.
    pub post: Vec<Vec<String>>,
    /// Where a step's standard output goes, one entry per step (the compile, then `post`): `None` for the compile log, or a private
    /// file (`{obj}.asmproc.c`): asm-processor's first pass, `asm_processor.py -O2 src/x.c > build/src/x.c`, the compiler's input.
    pub stdout: Vec<Option<String>>,
    /// The unit compiles through asm-processor, which reads the C file itself and writes `#line 1 "<the file it read>"`: the candidate
    /// is written without the plan's own `#line`, and the private file's name in what asm-processor writes becomes `source_token`,
    /// so its output is the tree's, byte for byte, but for the candidate.
    pub asm_processor: bool,
    cheat: Regex,
}

impl ObjdiffPlan {
    pub fn from_value(value: &Value) -> Result<ObjdiffPlan, String> {
        let text = |key: &str| value[key].as_str().map(str::to_string).ok_or_else(|| format!("the objdiff plan has no `{key}`"));
        let words = |key: &str| -> Result<Vec<String>, String> {
            value[key]
                .as_array()
                .ok_or_else(|| format!("the objdiff plan has no `{key}`"))?
                .iter()
                .map(|word| word.as_str().map(str::to_string).ok_or_else(|| format!("`{key}` holds a non-string")))
                .collect()
        };
        let before = text("before")?;
        let number = |key: &str| value[key].as_u64().map(|n| n as usize).ok_or_else(|| format!("the objdiff plan has no `{key}`"));
        let (start, end) = (number("start")?, number("end")?);
        let comment_start = match value["comment_start"].as_u64().map(|n| n as usize) {
            Some(at) if at <= start && before.is_char_boundary(at) => Some(at),
            Some(_) => return Err("the objdiff plan's comment start is not before its definition".into()),
            None => None,
        };
        if start > end || end > before.len() || !before.is_char_boundary(start) || !before.is_char_boundary(end) {
            return Err("the objdiff plan's definition span is not inside its file".into());
        }
        Ok(ObjdiffPlan {
            cwd: PathBuf::from(text("cwd")?),
            compile_dir: value["compile_cwd"].as_str().map(PathBuf::from),
            source_dir: PathBuf::from(text("source_dir")?),
            source_token: text("source_token")?,
            extension: text("extension")?,
            before,
            start,
            end,
            comment_start,
            function_names: words("function_names")?,
            target: PathBuf::from(text("target")?),
            exe: PathBuf::from(text("exe")?),
            options: words("options")?,
            symbol: text("symbol")?,
            n_insns: value["n_insns"].as_i64().ok_or("the objdiff plan has no `n_insns`")?,
            protected: words("protected")?,
            post: match value.get("post") {
                None | Some(Value::Null) => vec![],
                Some(steps) => steps
                    .as_array()
                    .ok_or("the objdiff plan's `post` is not a list")?
                    .iter()
                    .map(|step| {
                        step.as_array()
                            .filter(|words| !words.is_empty())
                            .ok_or_else(|| "a step of `post` is not a command".to_string())?
                            .iter()
                            .map(|word| word.as_str().map(str::to_string).ok_or_else(|| "`post` holds a non-string".to_string()))
                            .collect()
                    })
                    .collect::<Result<_, String>>()?,
            },
            stdout: match value.get("stdout") {
                None | Some(Value::Null) => vec![],
                Some(list) => list
                    .as_array()
                    .ok_or("the objdiff plan's `stdout` is not a list")?
                    .iter()
                    .map(|entry| match entry {
                        Value::Null => Ok(None),
                        Value::String(path) => Ok(Some(path.clone())),
                        _ => Err("`stdout` holds neither a path nor null".to_string()),
                    })
                    .collect::<Result<_, String>>()?,
            },
            asm_processor: value["asm_processor"].as_bool().unwrap_or(false),
            cheat: Regex::new(&text("cheat")?).map_err(|error| format!("the objdiff plan's assembly pattern is not a pattern: {error}"))?,
        })
    }

    /// The working directory of the compile's commands.
    pub fn compile_cwd(&self) -> &Path {
        self.compile_dir.as_deref().unwrap_or(&self.cwd)
    }

    /// Where a candidate of this job is written: beside the real source, under a name no build of the project knows.
    pub fn temp_source(&self, job: &Path) -> PathBuf {
        let name = job.file_name().map(|name| name.to_string_lossy().into_owned()).unwrap_or_default();
        self.source_dir.join(format!(".decomp-judge-{}-{}{}", std::process::id(), name, self.extension))
    }

    /// The unit's file with the candidate where the current definition was (what `ForkEngine._place` writes for a definition with
    /// nothing around it; for a function the file does not define yet, `before` is the file with the place `_insert_in_order` picks
    /// at `start`), after a `#line` that keeps the file's name in the object. The candidate's code is what Python's `csource.find`
    /// spans (`python_span`): a comment on the lines above it is left out, as the app leaves it out, and one on the definition's own
    /// first line comes with the code and replaces the file's comment above the definition (`comment_start`), as the app's does.
    /// `Err`: the candidate is more than one function definition (and comments), or mentions assembly, and the app's judge handles
    /// it (it places includes, prototypes and pragmas around a definition, and refuses assembly).
    pub fn splice(&self, candidate: &str) -> Result<String, String> {
        if self.cheat.is_match(&blank_comments(candidate)) {
            // (`forkengine._CHEAT` is matched on the source without its comments)
            return Err("the candidate mentions assembly (the app refuses it)".into());
        }
        let (start, end) = python_span(candidate, &self.function_names)?;
        let code = candidate[start..end].trim_end_matches('\n');
        let commented = code.trim_start().starts_with("//") || code.trim_start().starts_with("/*");
        let at = if commented { self.comment_start.unwrap_or(self.start) } else { self.start };
        let mut file = String::with_capacity(self.before.len() + code.len() + 64);
        if !self.asm_processor {
            file.push_str(&format!("#line 1 \"{}\"\n", self.source_token));
        }
        file.push_str(&self.before[..at]);
        file.push_str(code);
        file.push('\n');
        file.push_str(&self.before[self.end..]);
        Ok(file)
    }
}

/// `code` with its comments made spaces (their newlines kept), string and character literals as they are: what Python's
/// `csource._code_only` makes of the lines a definition's declarator is on.
pub fn blank_comments(code: &str) -> String {
    let bytes = code.as_bytes();
    let mut out = bytes.to_vec();
    let mut index = 0;
    while index < bytes.len() {
        match bytes[index] {
            b'/' if bytes.get(index + 1) == Some(&b'/') => {
                while index < bytes.len() && bytes[index] != b'\n' {
                    out[index] = b' ';
                    index += 1;
                }
            }
            b'/' if bytes.get(index + 1) == Some(&b'*') => {
                let close = code[index + 2..].find("*/").map(|at| index + 2 + at + 2).unwrap_or(bytes.len());
                for at in index..close {
                    if bytes[at] != b'\n' {
                        out[at] = b' ';
                    }
                }
                index = close;
            }
            quote @ (b'"' | b'\'') => {
                index += 1;
                while index < bytes.len() && bytes[index] != quote && bytes[index] != b'\n' {
                    index += if bytes[index] == b'\\' { 2 } else { 1 };
                }
                index += 1;
            }
            _ => index += 1,
        }
    }
    // (only ASCII bytes were replaced, each by a space: still UTF-8, and every offset is the source's)
    String::from_utf8(out).unwrap_or_else(|_| code.to_string())
}

/// The span of the candidate's definition as Python's `csource.find` gives it (`forkengine._place` places exactly that text): from
/// the start of the line the name is on, up through the lines above that are part of the declaration (a return type or storage
/// class on lines of their own), to the body's closing brace. What is outside the span may only be comments and white space (the
/// app leaves comments out; anything else it places or refuses in ways this does not reproduce: `Err`).
pub fn python_span(candidate: &str, names: &[String]) -> Result<(usize, usize), String> {
    let blank = blank_comments(candidate);
    let first = blank.find(|c: char| !c.is_whitespace()).ok_or("the candidate is empty")?;
    if blank[first..].starts_with('#') {
        return Err("the candidate starts with a directive".into());
    }
    let head_end = blank.find('{').ok_or("not a braced function body")?;
    let head = &blank[..head_end];
    let at = names
        .iter()
        .find_map(|name| {
            let mut from = 0;
            while let Some(found) = head[from..].find(name.as_str()) {
                let at = from + found;
                let before_ok = at == 0 || {
                    let byte = head.as_bytes()[at - 1];
                    !(byte.is_ascii_alphanumeric() || byte == b'_' || byte == b':' || byte == b'~')
                };
                if before_ok && head[at + name.len()..].trim_start().starts_with('(') {
                    return Some(at);
                }
                from = at + name.len();
            }
            None
        })
        .ok_or("the declarator does not name the function")?;
    // `csource.find`: the line's start, then each line above that is part of the declaration
    let mut start = head[..at].rfind('\n').map(|at| at + 1).unwrap_or(0);
    let prefix = Regex::new(r"^[\w\s*&:<>,]+$").expect("a pattern");
    while start > 1 {
        let prev_end = start - 1;
        let prev_start = blank[..prev_end].rfind('\n').map(|at| at + 1).unwrap_or(0);
        let prev = blank[prev_start..prev_end].trim();
        if !prev.is_empty() && !prev.ends_with([';', '}', '{', ')']) && !prev.starts_with('#') && prefix.is_match(prev) {
            start = prev_start;
        } else {
            break;
        }
    }
    if !blank[..start].trim().is_empty() {
        return Err("something other than a comment comes before the definition".into());
    }
    let end = blank.rfind('}').ok_or("not a braced function body")?;
    only_the_definition(blank[start..=end].trim(), names)?;
    if !blank[end + 1..].trim().is_empty() {
        return Err("something follows the definition".into());
    }
    Ok((start, end + 1))
}

/// asm-processor's output for the private file `written` as it is for the tree's own: it names the file it read in its `#line`
/// lines (`#line 1 "<path>"`, and `#line N "<path>"` after an include), which is the private file's path; everything else it writes
/// comes from the file's text.
pub fn as_the_trees(output: &[u8], written: &str, source_token: &str) -> Vec<u8> {
    let (from, to) = (format!("\"{written}\""), format!("\"{source_token}\""));
    let mut out = Vec::with_capacity(output.len());
    for line in output.split_inclusive(|byte| *byte == b'\n') {
        if line.starts_with(b"#line") {
            let text = String::from_utf8_lossy(line);
            if text.contains(&from) && std::str::from_utf8(line).is_ok() {
                out.extend_from_slice(text.replace(&from, &to).as_bytes());
                continue;
            }
        }
        out.extend_from_slice(line);
    }
    out
}

/// Whether `code` is exactly one function definition named one of `names`: a declarator (no `;`, no preprocessor line, no comment
/// before it) naming the function, then a braced body, then nothing. Strings, character literals and comments are skipped.
pub fn only_the_definition(code: &str, names: &[String]) -> Result<(), String> {
    if code.is_empty() {
        return Err("the candidate is empty".into());
    }
    if code.starts_with("//") || code.starts_with("/*") || code.starts_with('#') {
        return Err("the candidate starts with a comment or a directive".into());
    }
    let bytes = code.as_bytes();
    let (mut index, mut depth, mut head_end, mut body_end) = (0usize, 0i32, None, None);
    let mut head = String::new();
    let mut line_start = true;
    while index < bytes.len() {
        let byte = bytes[index];
        let next = bytes.get(index + 1).copied();
        match byte {
            b'/' if next == Some(b'/') => {
                while index < bytes.len() && bytes[index] != b'\n' {
                    index += 1;
                }
                continue;
            }
            b'/' if next == Some(b'*') => {
                index += 2;
                while index + 1 < bytes.len() && !(bytes[index] == b'*' && bytes[index + 1] == b'/') {
                    index += 1;
                }
                index += 2;
                continue;
            }
            b'"' | b'\'' => {
                let quote = byte;
                index += 1;
                while index < bytes.len() && bytes[index] != quote {
                    if bytes[index] == b'\\' {
                        index += 1;
                    }
                    index += 1;
                }
                if head_end.is_none() {
                    head.push(' ');
                }
                index += 1;
                line_start = false;
                continue;
            }
            b'#' if line_start && head_end.is_none() => return Err("a directive before the definition".into()),
            b'{' => {
                if head_end.is_none() {
                    head_end = Some(index);
                }
                depth += 1;
            }
            b'}' => {
                depth -= 1;
                if depth == 0 && head_end.is_some() && body_end.is_none() {
                    body_end = Some(index);
                    break;
                }
                if depth < 0 {
                    return Err("unbalanced braces".into());
                }
            }
            b';' if head_end.is_none() => return Err("a declaration before the definition".into()),
            _ => {}
        }
        if head_end.is_none() {
            head.push(byte as char);
        }
        line_start = byte == b'\n' || (line_start && (byte == b' ' || byte == b'\t'));
        index += 1;
    }
    let (Some(_), Some(end)) = (head_end, body_end) else { return Err("not a braced function body".into()) };
    if !code[end + 1..].trim().is_empty() {
        return Err("something follows the definition".into());
    }
    let named = names.iter().any(|name| {
        let Some(at) = head.find(name.as_str()) else { return false };
        let before_ok = at == 0 || !head.as_bytes()[at - 1].is_ascii_alphanumeric() && head.as_bytes()[at - 1] != b'_';
        before_ok && head[at + name.len()..].trim_start().starts_with('(')
    });
    if !named {
        return Err("the declarator does not name the function".into());
    }
    Ok(())
}

/// objdiff's match percentage as a score on the engine's scale (0 = matched): `forkengine.scaled`, with Python's rounding (half to even).
pub fn scaled(percent: Option<f64>, n_insns: i64) -> i64 {
    let Some(percent) = percent else { return n_insns * 100 };
    if percent >= 100.0 {
        return 0;
    }
    (((1.0 - percent / 100.0) * n_insns as f64 * 100.0).round_ties_even() as i64).max(1)
}

const MARKS: [(&str, &str); 7] = [
    ("DIFF_NONE", " "),
    ("DIFF_REPLACE", "|"),
    ("DIFF_DELETE", "<"),
    ("DIFF_INSERT", ">"),
    ("DIFF_OP_MISMATCH", "|"),
    ("DIFF_ARG_MISMATCH", "i"),
    ("", " "),
];

fn mark(kind: Option<&str>) -> &'static str {
    match kind {
        None => " ",
        Some(kind) => MARKS.iter().find(|(name, _)| *name == kind).map(|(_, mark)| *mark).unwrap_or("|"),
    }
}

/// `objdiff._sym`: the function the object defines (a symbol it only refers to is not it).
fn defined<'a>(object: &'a Value, name: &str) -> Option<&'a Value> {
    object["symbols"].as_array()?.iter().filter(|symbol| symbol["name"].as_str() == Some(name)).find(|symbol| {
        symbol["kind"].as_str() != Some("SYMBOL_FUNCTION")
            || symbol["size"].as_i64().unwrap_or(0) > 0
            || symbol["instructions"].as_array().is_some_and(|rows| !rows.is_empty())
    })
}

fn formatted(row: &Value) -> String {
    row["instruction"]["formatted"].as_str().unwrap_or("").to_string()
}

/// What `objdiff.diff` + `forkengine._attempt` make of objdiff's JSON for a candidate that is not an exact match: the score, or `Err`
/// (declined: the app's judge handles it) when a protected function no longer matches or the symbol is missing from the target.
pub fn judge_diff(data: &Value, symbol: &str, n_insns: i64, protected: &[String]) -> Result<Linked, String> {
    let left = defined(&data["left"], symbol).ok_or_else(|| format!("{symbol} isn't in the target object"))?;
    let right = defined(&data["right"], symbol).filter(|right| {
        right["kind"].as_str() == Some("SYMBOL_FUNCTION") && right["instructions"].as_array().is_some_and(|rows| !rows.is_empty())
    });
    let empty = vec![];
    let lrows = left["instructions"].as_array().unwrap_or(&empty);
    let rrows = right.and_then(|right| right["instructions"].as_array()).unwrap_or(&empty);
    let mut rows: Vec<[String; 3]> = Vec::new();
    for k in 0..lrows.len().max(rrows.len()) {
        let (lr, rr) = (lrows.get(k), rrows.get(k));
        let kind = lr.and_then(|row| row["diff_kind"].as_str()).filter(|kind| !kind.is_empty()).or_else(|| rr.and_then(|row| row["diff_kind"].as_str()));
        rows.push([mark(kind).to_string(), lr.map(formatted).unwrap_or_default(), rr.map(formatted).unwrap_or_default()]);
    }
    let mut percent = right.and_then(|right| if right.get("match_percent").is_some() { right["match_percent"].as_f64() } else { left["match_percent"].as_f64() });
    if right.is_some() && percent.is_none() {
        let same = !lrows.is_empty() && lrows.len() == rrows.len() && rows.iter().all(|row| row[0] == " ");
        percent = Some(if same { 100.0 } else { 0.0 });
    }
    let built: Vec<&str> = data["right"]["symbols"]
        .as_array()
        .map(|symbols| {
            symbols
                .iter()
                .filter(|s| s["kind"].as_str() == Some("SYMBOL_FUNCTION") && s["instructions"].as_array().is_some_and(|rows| !rows.is_empty()))
                .filter_map(|s| s["name"].as_str())
                .collect()
        })
        .unwrap_or_default();
    let unit_score = |name: &str| -> f64 {
        if !built.contains(&name) {
            return 0.0;
        }
        data["left"]["symbols"]
            .as_array()
            .and_then(|symbols| {
                symbols.iter().find(|s| {
                    s["name"].as_str() == Some(name) && s["kind"].as_str() == Some("SYMBOL_FUNCTION") && s["instructions"].as_array().is_some_and(|r| !r.is_empty())
                })
            })
            .and_then(|s| s["match_percent"].as_f64())
            .unwrap_or(0.0)
    };
    let broken: Vec<&String> = protected.iter().filter(|name| unit_score(name) < 100.0).collect();
    if !broken.is_empty() {
        return Err(format!("the candidate breaks matched function(s) {}", broken.iter().take(3).map(|n| n.as_str()).collect::<Vec<_>>().join(", ")));
    }
    let exact = percent.unwrap_or(0.0) >= 100.0;
    let score = if exact { 0 } else { scaled(Some(percent.unwrap_or(0.0)), n_insns) };
    let mut hash = Sha256::new();
    for row in &rows {
        hash.update(row[2].as_bytes());
        hash.update(b"\n");
    }
    let output = format!("rs1o:{}", hash.finalize().iter().map(|byte| format!("{byte:02x}")).collect::<String>());
    Ok(Linked { exact, score, output, rows, problems: vec![] })
}

fn run_objdiff(plan: &ObjdiffPlan, base: &Path, timeout: Duration) -> Result<Value, String> {
    let mut command = Command::new(&plan.exe);
    command.arg("--no-color").args(["diff", "-o", "-", "--format", "json"]);
    for option in &plan.options {
        command.args(["-c", option]);
    }
    command.args(["-1"]).arg(&plan.target).args(["-2"]).arg(base).arg(&plan.symbol);
    let mut child = command.current_dir(&plan.cwd).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().map_err(|error| format!("cannot start objdiff: {error}"))?;
    let started = Instant::now();
    let (mut out, mut err) = (child.stdout.take().ok_or("no objdiff stdout")?, child.stderr.take().ok_or("no objdiff stderr")?);
    let reader = std::thread::spawn(move || {
        use std::io::Read;
        let mut text = Vec::new();
        let _ = out.read_to_end(&mut text);
        text
    });
    let errors = std::thread::spawn(move || {
        use std::io::Read;
        let mut text = Vec::new();
        let _ = err.read_to_end(&mut text);
        text
    });
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) => {}
            Err(error) => return Err(format!("waiting for objdiff failed: {error}")),
        }
        if started.elapsed() >= timeout {
            let _ = child.kill();
            let _ = child.wait();
            return Err("objdiff timed out".into());
        }
        std::thread::sleep(Duration::from_millis(2));
    };
    let text = reader.join().unwrap_or_default();
    let error_text = String::from_utf8_lossy(&errors.join().unwrap_or_default()).into_owned();
    if !status.success() {
        // (including "Symbol address out of section bounds": the app retries that on temporary views of the objects, forks/objdiff.py)
        let tail: String = error_text.trim().chars().rev().take(300).collect::<Vec<_>>().into_iter().rev().collect();
        return Err(format!("objdiff failed: {tail}"));
    }
    serde_json::from_slice(&text).map_err(|error| format!("objdiff's answer is not JSON: {error}"))
}

/// The `Linker` of an objdiff plan: the compiled object's bytes in, the score out.
pub fn linker(plan: &Plan) -> Result<Linker, String> {
    let objdiff = plan.objdiff.clone().ok_or("the plan has no objdiff block")?;
    if !objdiff.exe.is_file() {
        return Err(format!("objdiff is not at {}", objdiff.exe.display()));
    }
    if !objdiff.target.is_file() {
        return Err(format!("the target object {} is missing", objdiff.target.display()));
    }
    let folder = plan.stage.join("diff");
    std::fs::create_dir_all(&folder).map_err(|error| format!("cannot make {}: {error}", folder.display()))?;
    let (timeout, counter) = (plan.timeout, Arc::new(AtomicU64::new(0)));
    Ok(Box::new(move |object: &[u8]| {
        let base = folder.join(format!("{}.o", counter.fetch_add(1, Ordering::Relaxed)));
        std::fs::write(&base, object).map_err(|error| format!("cannot write the object: {error}"))?;
        let answer = run_objdiff(&objdiff, &base, timeout);
        let _ = std::fs::remove_file(&base);
        judge_diff(&answer?, &objdiff.symbol, objdiff.n_insns, &objdiff.protected)
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn names() -> Vec<String> {
        vec!["lerp".to_string()]
    }

    #[test]
    fn a_single_definition_is_accepted_whatever_its_layout() {
        assert!(only_the_definition("f32 lerp(f32 a, f32 b, f32 t) {\n    return a + (b - a) * t;\n}", &names()).is_ok());
        assert!(only_the_definition("f32\nlerp (f32 a)\n{\n    char *s = \"}{;\";\n    return a; /* } */\n}\n", &names()).is_ok());
        assert!(only_the_definition("static inline f32 lerp(f32 a) { if (a) { return 1; } return a; }", &names()).is_ok());
    }

    #[test]
    fn more_than_one_definition_a_declaration_or_a_directive_is_not_a_single_definition() {
        for code in [
            "#include \"x.h\"\nf32 lerp(f32 a) { return a; }",
            "f32 helper(f32 a);\nf32 lerp(f32 a) { return a; }",
            "f32 lerp(f32 a) { return a; }\nf32 other(void) { return 0; }",
            "// the comment\nf32 lerp(f32 a) { return a; }",
            "f32 other(f32 a) { return a; }",
            "f32 lerp(f32 a) { return a; ",
            "",
        ] {
            assert!(only_the_definition(code, &names()).is_err(), "{code:?}");
        }
        assert!(only_the_definition("f32 notlerp(f32 a) { return a; }", &names()).is_err(), "a name inside another name");
    }

    #[test]
    fn scores_round_as_python_does() {
        assert_eq!(scaled(None, 21), 2100);
        assert_eq!(scaled(Some(100.0), 21), 0);
        assert_eq!(scaled(Some(99.999), 21), 1);
        assert_eq!(scaled(Some(50.0), 21), 1050);
        assert_eq!(scaled(Some(97.5), 2), 5, "(1 - 0.975) * 2 * 100 = 5.000000000000004: rounds to 5");
        assert_eq!(scaled(Some(75.0), 2), 50);
        assert_eq!(scaled(Some(99.75), 2), 1, "a miss never scores below 1");
        assert_eq!(scaled(Some(98.75), 2), 2);
        assert_eq!(scaled(Some(98.25), 2), 3);
        assert_eq!(scaled(Some(87.5), 2), 25);
        assert_eq!(scaled(Some(12.5), 4), 350);
        assert_eq!(scaled(Some(0.5), 1), 100, "99.5 / 0.5000000000000004 exactly as Python computes them");
    }

    fn side(functions: &[(&str, Option<f64>, &[(&str, &str)])]) -> Value {
        json!({"symbols": functions.iter().map(|(name, percent, rows)| json!({
            "name": name, "kind": "SYMBOL_FUNCTION", "size": 4 * rows.len(), "match_percent": percent,
            "instructions": rows.iter().map(|(kind, text)| json!({"diff_kind": kind, "instruction": {"formatted": text}})).collect::<Vec<_>>(),
        })).collect::<Vec<_>>()})
    }

    #[test]
    fn a_miss_scores_by_its_percentage_and_a_match_is_exact() {
        // objdiff reports the percentage on the target's (left) symbols and the marks on both sides' rows
        let target = side(&[("lerp", Some(50.0), &[("DIFF_REPLACE", "addiu a0,a0,1"), ("DIFF_NONE", "jr ra")]), ("other", Some(100.0), &[("DIFF_NONE", "jr ra")])]);
        let miss = side(&[("lerp", Some(50.0), &[("DIFF_REPLACE", "addiu a0,a0,2"), ("DIFF_NONE", "jr ra")]), ("other", Some(100.0), &[("DIFF_NONE", "jr ra")])]);
        let linked = judge_diff(&json!({"left": target, "right": miss}), "lerp", 21, &["other".to_string()]).unwrap();
        assert!(!linked.exact);
        assert_eq!(linked.score, scaled(Some(50.0), 21));
        assert_eq!(linked.rows[0], ["|".to_string(), "addiu a0,a0,1".to_string(), "addiu a0,a0,2".to_string()]);
        assert_eq!(linked.rows[1], [" ".to_string(), "jr ra".to_string(), "jr ra".to_string()]);
        assert!(linked.output.starts_with("rs1o:"));
        let same = side(&[("lerp", Some(100.0), &[("DIFF_NONE", "addiu a0,a0,1"), ("DIFF_NONE", "jr ra")]), ("other", Some(100.0), &[("DIFF_NONE", "jr ra")])]);
        let linked = judge_diff(&json!({"left": same, "right": same}), "lerp", 21, &[]).unwrap();
        assert!(linked.exact && linked.score == 0);
    }

    #[test]
    fn a_broken_neighbour_or_a_missing_target_is_declined_and_a_missing_function_scores_worst() {
        let broke_target = side(&[("lerp", Some(50.0), &[("DIFF_REPLACE", "jr ra")]), ("other", Some(80.0), &[("DIFF_REPLACE", "jr ra")])]);
        let broke = side(&[("lerp", Some(50.0), &[("DIFF_REPLACE", "nop")]), ("other", Some(80.0), &[("DIFF_REPLACE", "nop")])]);
        let error = judge_diff(&json!({"left": broke_target, "right": broke}), "lerp", 3, &["other".to_string()]).unwrap_err();
        assert!(error.contains("other"), "{error}");
        let target = side(&[("lerp", None, &[("DIFF_NONE", "jr ra")]), ("other", Some(100.0), &[("DIFF_NONE", "jr ra")])]);
        let gone = side(&[("other", Some(100.0), &[("DIFF_NONE", "jr ra")])]);
        let linked = judge_diff(&json!({"left": target, "right": gone}), "lerp", 3, &["other".to_string()]).unwrap();
        assert!(!linked.exact && linked.score == 300, "an object without the function scores n_insns * 100: {}", linked.score);
        assert!(judge_diff(&json!({"left": gone, "right": gone}), "lerp", 3, &[]).is_err(), "the target lacks the symbol");
        let dropped = side(&[("lerp", Some(50.0), &[("DIFF_REPLACE", "nop")])]);
        let error = judge_diff(&json!({"left": target, "right": dropped}), "lerp", 3, &["other".to_string()]).unwrap_err();
        assert!(error.contains("other"), "a protected function the object no longer defines is a broken one: {error}");
    }

    #[test]
    fn a_function_the_object_only_refers_to_is_not_defined() {
        let target = json!({"symbols": [{"name": "lerp", "kind": "SYMBOL_FUNCTION", "size": 4, "match_percent": 100.0, "instructions": [{"instruction": {"formatted": "jr ra"}}]}]});
        let object = json!({"symbols": [{"name": "lerp", "kind": "SYMBOL_FUNCTION", "size": 0, "instructions": []}]});
        let linked = judge_diff(&json!({"left": target, "right": object}), "lerp", 1, &[]).unwrap();
        assert!(!linked.exact && linked.score == 100, "a call to a function the object does not define reads as not built");
    }

    fn plan_with(before: &str, start: usize, end: usize) -> ObjdiffPlan {
        ObjdiffPlan::from_value(&json!({
            "cwd": "/p", "source_dir": "/p/src", "source_token": "src/game.c", "extension": ".c", "before": before, "start": start, "end": end,
            "function_names": ["lerp"], "target": "/p/t.o", "exe": "/p/objdiff", "options": [], "symbol": "lerp", "n_insns": 3, "protected": [],
            "cheat": r"\b(__asm__|__asm|asm|_asm)\b|INCLUDE_ASM"
        }))
        .unwrap()
    }

    #[test]
    fn a_candidate_goes_where_the_definition_was_and_keeps_the_files_name() {
        let before = "int g;\n\nint lerp(int a)\n{\n    return a;\n}\n\nint h(void) { return 1; }\n";
        let start = before.find("int lerp").unwrap();
        let end = before.find("\nint h").unwrap();
        let plan = plan_with(before, start, end);
        let file = plan.splice("  int lerp(int a) { return a + 1; }\n\n").unwrap();
        // (the code from its line's start, as Python's `csource.find` spans it)
        assert_eq!(file, "#line 1 \"src/game.c\"\nint g;\n\n  int lerp(int a) { return a + 1; }\n\nint h(void) { return 1; }\n");
        assert!(plan.splice("int lerp(int a) { asm(\"nop\"); return a; }").is_err());
        assert!(plan.splice("#include \"x.h\"\nint lerp(int a) { return a; }").is_err());
        assert!(plan.splice("int lerp(int a) { return a; }\nint other;").is_err());
        assert!(plan.temp_source(Path::new("/stage/jobs/7")).ends_with(format!(".decomp-judge-{}-7.c", std::process::id())));
        assert!(ObjdiffPlan::from_value(&json!({"before": "é", "start": 1, "end": 1})).is_err());
    }

    #[test]
    fn comments_around_a_candidate_are_placed_as_the_app_places_them() {
        // the spans below are Python's `csource.find` of each candidate (checked with it); `_place` writes that text, and one that
        // starts with a comment replaces the file's comment above the definition
        let before = "int g;\n\n/* old */\nint lerp(int a)\n{\n    return a;\n}\n\nint h(void) { return 1; }\n";
        let start = before.find("int lerp").unwrap();
        let end = before.find("\nint h").unwrap();
        let mut plan = plan_with(before, start, end);
        plan.comment_start = Some(before.find("/* old */").unwrap());
        let spans = [
            ("/* Says. */ int lerp(int a) { return a; }\n", "/* Says. */ int lerp(int a) { return a; }"),
            ("// one\n/* two\n three */\nstatic int\nlerp(int a)\n{\n    return a; /* } */\n}\n// after\n", "static int\nlerp(int a)\n{\n    return a; /* } */\n}"),
            ("/* a\n b */ int lerp(int a) { return a; }", " b */ int lerp(int a) { return a; }"),
            ("/* c */ static\nint lerp(int a) { return a; }", "/* c */ static\nint lerp(int a) { return a; }"),
        ];
        for (candidate, code) in spans {
            let (from, to) = python_span(candidate, &names()).unwrap();
            assert_eq!(candidate[from..to].trim_end_matches('\n'), code, "{candidate:?}");
        }
        // a comment on the definition's first line replaces the file's; one on lines of its own is left out and the file's stays
        let file = plan.splice("/* Says. */ int lerp(int a) { return a; }\n").unwrap();
        assert_eq!(file, "#line 1 \"src/game.c\"\nint g;\n\n/* Says. */ int lerp(int a) { return a; }\n\nint h(void) { return 1; }\n");
        let file = plan.splice("// new\nint lerp(int a) { return a; }\n// trailing\n").unwrap();
        assert_eq!(file, "#line 1 \"src/game.c\"\nint g;\n\n/* old */\nint lerp(int a) { return a; }\n\nint h(void) { return 1; }\n");
        // a comment that mentions assembly is a comment (the app strips comments before its check)
        assert!(plan.splice("// was asm(\"nop\")\nint lerp(int a) { return a; }").is_ok());
        assert!(plan.splice("int lerp(int a) { /* } */ return a; } // }").is_ok());
    }
}
