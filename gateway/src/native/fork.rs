//! Fork (project mode) projects' own tools, answered by the gateway: `read_file`, `search_code` and the fork form of
//! `list_functions`, each reproducing its handler in `src/decompnet/app/forkengine.py` exactly (`ForkEngine.read_file`,
//! `ForkEngine.search`, `ForkEngine.list_functions`).
//!
//! The two file tools read the project's folder (the app sends it with the project's routes) and never write it. They
//! follow `ForkProject.safe_path`: nothing outside the folder, nothing under `.git`. Whatever Python's behaviour
//! can't be shown to be the same is `None`, and the reader and the app answer: a path that isn't plain, a file that
//! isn't UTF-8, a symlink among the files searched, a regular expression outside the subset below, a glob outside the
//! subset below, a line Python's Unicode rules (`\w`, `\s`...) and Rust's might read differently.

use std::fs;
use std::path::{Path, PathBuf};

use regex::{Regex, RegexBuilder};
use rusqlite::Connection;
use serde_json::Value;

use super::{field, rows, Project, Py};

/// `forks/project.py` STATE: the folder decompdecomp keeps inside a project.
const STATE: &str = ".decomp-wtf";
/// The most a file read as text may be (`ForkEngine.read_file`).
const READ_LIMIT: u64 = 4 * 1024 * 1024;
/// A file searched past this size is left to the app (Python reads it whole; so would the gateway, but a project's
/// own source files are never this large).
const SEARCH_LIMIT: u64 = 16 * 1024 * 1024;

/// Python's `str.isspace()` for one character.
fn py_space(c: char) -> bool {
    matches!(c, '\t' | '\n' | '\u{b}' | '\u{c}' | '\r' | '\u{1c}'..='\u{20}' | '\u{85}' | '\u{a0}' | '\u{1680}'
        | '\u{2000}'..='\u{200a}' | '\u{2028}' | '\u{2029}' | '\u{202f}' | '\u{205f}' | '\u{3000}')
}

/// Python's `str.strip()`.
fn py_strip(s: &str) -> &str {
    s.trim_matches(py_space)
}

/// Python's `str.splitlines()` (line ends dropped): `\n`, `\v`, `\f`, `\r`, `\x1c`-`\x1e`, `\x85`, U+2028, U+2029,
/// `\r\n` as one.
fn splitlines(text: &str) -> Vec<&str> {
    let mut lines = Vec::new();
    let mut start = 0;
    let mut chars = text.char_indices().peekable();
    while let Some((i, c)) = chars.next() {
        if matches!(c, '\n' | '\u{b}' | '\u{c}' | '\r' | '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}') {
            lines.push(&text[start..i]);
            start = i + c.len_utf8();
            if c == '\r' && chars.peek().is_some_and(|(_, next)| *next == '\n') {
                chars.next();
                start += 1;
            }
        }
    }
    if start < text.len() {
        lines.push(&text[start..]);
    }
    lines
}

/// A file's text as Python's `read_text(errors="replace", encoding="utf-8")` gives it, when that is plain UTF-8
/// (`None` otherwise: how Python replaces an invalid byte isn't reproduced). Text mode turns `\r\n` and `\r` into `\n`.
fn read_text(path: &Path) -> Option<String> {
    let bytes = fs::read(path).ok()?;
    let text = String::from_utf8(bytes).ok()?;
    Some(if text.contains('\r') { text.replace("\r\n", "\n").replace('\r', "\n") } else { text })
}

/// A JSON integer (not a boolean, not a float).
fn integer(value: &Value) -> Option<i64> {
    if value.is_boolean() {
        return None;
    }
    value.as_i64()
}

/// The argument names a tool takes; the app's own checks (and errors) apply to any other.
fn only(arguments: &Value, names: &[&str]) -> bool {
    arguments.as_object().is_some_and(|o| o.keys().all(|k| names.contains(&k.as_str())))
}

/// An optional string argument.
fn text<'a>(arguments: &'a Value, name: &str) -> Option<Option<&'a str>> {
    match arguments.get(name) {
        None => Some(None),
        Some(Value::String(s)) => Some(Some(s.as_str())),
        _ => None,
    }
}

/// An optional integer argument.
fn number(arguments: &Value, name: &str) -> Option<Option<i64>> {
    match arguments.get(name) {
        None => Some(None),
        Some(v) => Some(Some(integer(v)?)),
    }
}

/// The project folder as `ForkProject(Path(root)).root`, canonical, when it is a folder.
fn project_root(root: &str) -> Option<PathBuf> {
    if root.is_empty() {
        return None;
    }
    let path = fs::canonicalize(root).ok()?;
    path.is_dir().then_some(path)
}

/// Files and folders the listing and the search leave out (`ForkEngine.read_file`'s `hidden`, `search`'s parts).
fn left_out(name: &str) -> bool {
    matches!(name, ".git" | "build" | STATE)
}

// ------------------------------------------------------------------------------------------------------ read_file

/// ForkEngine.read_file, through the tool's own argument names (tools.py `read_file`).
pub fn read_file(root: &str, arguments: &Value) -> Option<String> {
    if !only(arguments, &["path", "start", "count", "file_path", "offset", "limit"]) {
        return None;
    }
    let path = text(arguments, "path")?.unwrap_or("");
    let file_path = text(arguments, "file_path")?.unwrap_or("");
    let (start, count) = (number(arguments, "start")?.unwrap_or(1), number(arguments, "count")?.unwrap_or(200));
    let (offset, limit) = (number(arguments, "offset")?.unwrap_or(0), number(arguments, "limit")?.unwrap_or(0));
    // `path or file_path`, `offset or start`, `limit or count`
    let path = if path.is_empty() { file_path } else { path };
    if path.is_empty() {
        return None;
    }
    let start = if offset != 0 { offset } else { start };
    let count = if limit != 0 { limit } else { count };
    if !(-1_000_000_000_000..=1_000_000_000_000).contains(&start) {
        return None;
    }
    if !path.is_ascii() || path.contains(['\\', '\0']) || path.chars().any(|c| (c as u32) < 0x20 || c == '\u{7f}') {
        return None;
    }
    let root = project_root(root)?;
    let bare = path.trim_matches(|c: char| c.is_ascii_whitespace());
    let bare = bare.trim_matches('/');
    let target = if bare.is_empty() || bare == "." {
        root.clone()
    } else {
        if path.starts_with('/') || path.split('/').any(|part| part == "..") {
            return None;
        }
        let target = fs::canonicalize(root.join(path)).ok()?;
        if target == root || !target.starts_with(&root) {
            return None;
        }
        if target.strip_prefix(&root).ok()?.components().any(|c| c.as_os_str() == ".git") {
            return None;
        }
        target
    };
    if target.is_dir() {
        return folder(&root, &target, path);
    }
    if !target.is_file() {
        return None; // (the app says it isn't a file, and what the agent may have meant)
    }
    let size = fs::metadata(&target).ok()?.len();
    let head = {
        use std::io::Read;
        let mut buffer = vec![0u8; 8192];
        let mut file = fs::File::open(&target).ok()?;
        let mut filled = 0;
        while filled < buffer.len() {
            match file.read(&mut buffer[filled..]).ok()? {
                0 => break,
                n => filled += n,
            }
        }
        buffer.truncate(filled);
        buffer
    };
    if head.contains(&0) || size > READ_LIMIT {
        return None;
    }
    let content = read_text(&target)?;
    let lines = splitlines(&content);
    let start = start.max(1);
    let count = count.clamp(1, 600);
    let first = (start - 1) as usize;
    let chunk: Vec<&str> = lines.iter().skip(first).take(count as usize).copied().collect();
    let mut out = vec![format!("{path} (lines {start}-{} of {})", start + chunk.len() as i64 - 1, lines.len())];
    for (i, line) in chunk.iter().enumerate() {
        out.push(format!("{:5}  {line}", start + i as i64));
    }
    Some(out.join("\n"))
}

/// The listing of a folder (agents look around this way).
fn folder(_root: &Path, target: &Path, path: &str) -> Option<String> {
    let hidden = [".git", "build", STATE, "orig", "__pycache__", "node_modules"];
    let mut items: Vec<(bool, String, String)> = Vec::new(); // (is_file, lowercase name, name)
    for entry in fs::read_dir(target).ok()? {
        let entry = entry.ok()?;
        let name = entry.file_name().into_string().ok()?;
        if hidden.contains(&name.as_str()) || name.starts_with('.') {
            continue;
        }
        if !name.is_ascii() {
            return None; // (Python's lower() and its order for other names aren't reproduced)
        }
        let is_dir = fs::metadata(entry.path()).map(|m| m.is_dir()).unwrap_or(false);
        items.push((!is_dir, name.to_ascii_lowercase(), name));
    }
    items.sort_by(|a, b| (a.0, &a.1).cmp(&(b.0, &b.1)));
    if items.windows(2).any(|pair| pair[0].0 == pair[1].0 && pair[0].1 == pair[1].1) {
        return None; // (names that differ by case only: Python keeps the folder's own order)
    }
    let listing: Vec<String> =
        items.iter().take(300).map(|(is_file, _, name)| if *is_file { format!("  {name}") } else { format!("  {name}/") }).collect();
    let more = if items.len() > 300 { format!("\n  ... and {} more", items.len() - 300) } else { String::new() };
    let shown = py_strip(path);
    Some(format!("{} is a folder ({} entries):\n{}{}", if shown.is_empty() { "." } else { shown }, items.len(), listing.join("\n"), more))
}

// ---------------------------------------------------------------------------------------------------- search_code

/// How Python's `re` reads an agent's pattern, for the subset where Rust's regex means the same.
enum Pattern {
    /// Python's compile fails (an unbalanced parenthesis): `ForkEngine.search` searches for the text itself.
    Literal(String),
    /// The pattern, and whether a Unicode-aware class makes a line with non-ASCII text unsure.
    Regex(Regex, bool),
}

/// Translate a Python pattern to Rust's when both read it the same way; `None` when unsure.
fn python_pattern(pattern: &str) -> Option<Pattern> {
    if pattern.len() > 400 || pattern.chars().any(|c| (c as u32) < 0x20 || c == '\u{7f}') {
        return None;
    }
    let chars: Vec<char> = pattern.chars().collect();
    let mut out = String::new();
    let mut sensitive = false;
    // what the last token allows after it: a quantifier (atom), nothing (start, `(`, `|`, an assertion), or a lazy
    // `?` only (right after a quantifier)
    #[derive(PartialEq, Clone, Copy)]
    enum Last {
        Nothing,
        Atom,
        Assertion,
        Quantifier,
        Lazy,
    }
    let mut last = Last::Nothing;
    let mut depth = 0usize;
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        match c {
            '(' => {
                if chars.get(i + 1) == Some(&'?') {
                    if chars.get(i + 2) == Some(&':') {
                        out.push_str("(?:");
                        i += 3;
                    } else {
                        return None;
                    }
                } else {
                    out.push('(');
                    i += 1;
                }
                depth += 1;
                last = Last::Nothing;
            }
            ')' => {
                if depth == 0 {
                    return Some(Pattern::Literal(pattern.to_string())); // (unbalanced parenthesis: Python's error)
                }
                depth -= 1;
                out.push(')');
                last = Last::Atom;
                i += 1;
            }
            '|' => {
                out.push('|');
                last = Last::Nothing;
                i += 1;
            }
            '^' | '$' => {
                out.push(c);
                last = Last::Assertion;
                i += 1;
            }
            '.' => {
                out.push('.');
                last = Last::Atom;
                i += 1;
            }
            '*' | '+' | '?' => {
                match last {
                    Last::Atom => {
                        out.push(c);
                        last = Last::Quantifier;
                    }
                    Last::Quantifier if c == '?' => {
                        out.push('?');
                        last = Last::Lazy;
                    }
                    _ => return None, // (nothing to repeat, multiple repeat, possessive: Python's own rules)
                }
                i += 1;
            }
            '{' => {
                // Python reads `{m}`, `{m,}`, `{m,n}`, `{,n}` and `{,}` as a repeat and any other `{` as itself.
                let mut j = i + 1;
                let digits = |j: &mut usize| {
                    let from = *j;
                    while chars.get(*j).is_some_and(|c| c.is_ascii_digit()) {
                        *j += 1;
                    }
                    chars[from..*j].iter().collect::<String>()
                };
                let low = digits(&mut j);
                let mut high = None;
                if chars.get(j) == Some(&',') {
                    j += 1;
                    high = Some(digits(&mut j));
                }
                let closed = chars.get(j) == Some(&'}');
                if closed && !(low.is_empty() && high.is_none()) {
                    // a repeat: only the plain forms with sensible counts
                    if low.is_empty() || low.len() > 3 || high.as_ref().is_some_and(|h| h.len() > 3) {
                        return None;
                    }
                    let (m, n) = (low.parse::<u32>().ok()?, high.as_ref().and_then(|h| h.parse::<u32>().ok()));
                    if n.is_some_and(|n| n < m) {
                        return None;
                    }
                    if last != Last::Atom {
                        return None;
                    }
                    out.push_str(&chars[i..=j].iter().collect::<String>());
                    last = Last::Quantifier;
                    i = j + 1;
                } else {
                    out.push_str("\\{");
                    last = Last::Atom;
                    i += 1;
                }
            }
            '}' => {
                out.push_str("\\}");
                last = Last::Atom;
                i += 1;
            }
            '\\' => {
                let next = *chars.get(i + 1)?;
                match next {
                    'd' | 'w' | 's' | 'D' | 'W' | 'S' => {
                        sensitive = true;
                        out.push('\\');
                        out.push(next);
                        last = Last::Atom;
                    }
                    'b' | 'B' => {
                        sensitive = true;
                        out.push('\\');
                        out.push(next);
                        last = Last::Assertion;
                    }
                    c if c.is_ascii() && !c.is_ascii_alphanumeric() => {
                        out.push_str(&regex::escape(&c.to_string()));
                        last = Last::Atom;
                    }
                    _ => return None, // (backreferences, \n, \A, non-ASCII...)
                }
                i += 2;
            }
            '[' => {
                // A class: `[`, optional `^`, a first `]` is itself, then items up to the next `]`.
                let mut j = i + 1;
                let mut class = String::from("[");
                if chars.get(j) == Some(&'^') {
                    class.push('^');
                    j += 1;
                }
                let mut first = true;
                let mut closed = false;
                let mut previous: Option<char> = None; // a plain character a range may start at
                while j < chars.len() {
                    let ch = chars[j];
                    if ch == ']' && !first {
                        closed = true;
                        j += 1;
                        break;
                    }
                    first = false;
                    match ch {
                        '[' => return None,
                        '\\' => {
                            let escaped = *chars.get(j + 1)?;
                            match escaped {
                                'd' | 'w' | 's' | 'D' | 'W' | 'S' => {
                                    sensitive = true;
                                    class.push('\\');
                                    class.push(escaped);
                                    previous = None;
                                }
                                e if e.is_ascii() && !e.is_ascii_alphanumeric() => {
                                    class.push_str(&regex::escape(&e.to_string()));
                                    previous = Some(e);
                                }
                                _ => return None,
                            }
                            // a range may not end at a class: `[\d-z]` is Python's error
                            if chars.get(j + 2) == Some(&'-') && chars.get(j + 3).is_some_and(|c| *c != ']') && previous.is_none() {
                                return None;
                            }
                            j += 2;
                        }
                        '-' => {
                            let ends = chars.get(j + 1).is_none_or(|c| *c == ']');
                            match (previous, ends) {
                                (Some(from), false) => {
                                    // a range from `from` to the next character
                                    let to = *chars.get(j + 1)?;
                                    let to = if to == '\\' {
                                        let e = *chars.get(j + 2)?;
                                        if !(e.is_ascii() && !e.is_ascii_alphanumeric()) {
                                            return None;
                                        }
                                        j += 1;
                                        e
                                    } else {
                                        to
                                    };
                                    if to == '[' || to < from {
                                        return None;
                                    }
                                    class.push('-');
                                    class.push_str(&regex::escape(&to.to_string()));
                                    j += 2;
                                    previous = None;
                                    continue;
                                }
                                _ => {
                                    class.push_str("\\-");
                                    previous = Some('-');
                                }
                            }
                            j += 1;
                        }
                        '&' | '~' | '^' => {
                            if chars.get(j + 1) == Some(&ch) {
                                return None; // (Rust's set operations)
                            }
                            class.push('\\');
                            class.push(ch);
                            previous = Some(ch);
                            j += 1;
                        }
                        ch => {
                            class.push_str(&regex::escape(&ch.to_string()));
                            previous = Some(ch);
                            j += 1;
                        }
                    }
                }
                if !closed {
                    return Some(Pattern::Literal(pattern.to_string())); // (unterminated character set: Python's error)
                }
                class.push(']');
                out.push_str(&class);
                last = Last::Atom;
                i = j;
            }
            ']' => {
                out.push_str("\\]");
                last = Last::Atom;
                i += 1;
            }
            c => {
                out.push_str(&regex::escape(&c.to_string()));
                last = Last::Atom;
                i += 1;
            }
        }
    }
    if depth != 0 {
        return Some(Pattern::Literal(pattern.to_string())); // (missing ")": Python's error)
    }
    let regex = RegexBuilder::new(&out).size_limit(1 << 20).build().ok()?;
    Some(Pattern::Regex(regex, sensitive))
}

/// `_path_glob` of forkengine.py: `**` as a whole path component only.
fn path_glob(glob: &str) -> Option<String> {
    let glob = py_strip(glob);
    if !glob.is_ascii() || glob.contains("***") {
        return None;
    }
    let glob = glob.trim_start_matches('/');
    let chars: Vec<char> = glob.chars().collect();
    // `(?<=[^/])\*\*` -> `*/**`
    let mut first = String::new();
    let mut i = 0;
    while i < chars.len() {
        if chars[i] == '*' && chars.get(i + 1) == Some(&'*') && i > 0 && chars[i - 1] != '/' {
            first.push_str("*/**");
            i += 2;
        } else {
            first.push(chars[i]);
            i += 1;
        }
    }
    // `\*\*(?=[^/])` -> `**/*`
    let chars: Vec<char> = first.chars().collect();
    let mut second = String::new();
    let mut i = 0;
    while i < chars.len() {
        if chars[i] == '*' && chars.get(i + 1) == Some(&'*') && chars.get(i + 2).is_some_and(|c| *c != '/') {
            second.push_str("**/*");
            i += 2;
        } else {
            second.push(chars[i]);
            i += 1;
        }
    }
    Some(second)
}

/// One component of a glob: literal text or a pattern of `*` and `?`.
enum Part {
    Anywhere, // `**`
    Name(String),
    Wild(Vec<char>),
}

/// fnmatch of a name against `*`/`?` (case-sensitive, as pathlib's on POSIX).
fn wild(pattern: &[char], name: &[char]) -> bool {
    match pattern.split_first() {
        None => name.is_empty(),
        Some(('*', rest)) => (0..=name.len()).any(|skip| wild(rest, &name[skip..])),
        Some(('?', rest)) => !name.is_empty() && wild(rest, &name[1..]),
        Some((c, rest)) => name.first() == Some(c) && wild(rest, &name[1..]),
    }
}

/// The glob the app takes (`Path.glob`) when it is made of literal names, `*`/`?` patterns and one `**`.
fn glob_parts(glob: &str) -> Option<Vec<Part>> {
    if glob.is_empty() || glob.ends_with('/') || glob.contains("//") {
        return None;
    }
    let mut parts = Vec::new();
    let mut anywhere = 0;
    for component in glob.split('/') {
        if component == "**" {
            anywhere += 1;
            parts.push(Part::Anywhere);
        } else if component.is_empty() || component == "." || component == ".." || component.contains("**") {
            return None;
        } else if component.chars().any(|c| !(c.is_ascii_alphanumeric() || "_-.*? ".contains(c))) {
            return None;
        } else if component.contains(['*', '?']) {
            parts.push(Part::Wild(component.chars().collect()));
        } else {
            parts.push(Part::Name(component.to_string()));
        }
    }
    if anywhere > 1 || matches!(parts.last(), Some(Part::Anywhere)) {
        return None; // (a pattern ending in `**` lists folders only; more than one `**` may list a path twice)
    }
    Some(parts)
}

/// Entries of a folder, `None` when one is a symlink the walk would have to judge (Python's pathlib follows a
/// symlinked file and not a symlinked folder; the gateway leaves any symlink it would meet to the app).
struct Entry {
    name: String,
    is_dir: bool,
    is_file: bool,
}

fn entries(dir: &Path, interesting: &dyn Fn(&str) -> bool) -> Option<Vec<Entry>> {
    let mut out = Vec::new();
    for entry in fs::read_dir(dir).ok()? {
        let entry = entry.ok()?;
        let name = entry.file_name().into_string().ok()?;
        let kind = entry.file_type().ok()?;
        if kind.is_symlink() {
            if interesting(&name) {
                return None;
            }
            continue; // (not followed into, not matched)
        }
        out.push(Entry { name, is_dir: kind.is_dir(), is_file: kind.is_file() });
    }
    Some(out)
}

/// Every file `rglob` would give for the default extensions, or the glob's, as paths relative to `root`.
fn candidates(root: &Path, glob: Option<&str>) -> Option<Vec<Vec<String>>> {
    let mut found: Vec<Vec<String>> = Vec::new();
    match glob {
        None => {
            let wanted = |name: &str| ["c", "cc", "cpp", "h", "hpp", "inc"].iter().any(|ext| name.ends_with(&format!(".{ext}")));
            let mut stack: Vec<(PathBuf, Vec<String>)> = vec![(root.to_path_buf(), Vec::new())];
            while let Some((dir, rel)) = stack.pop() {
                for entry in entries(&dir, &wanted)? {
                    let mut path = rel.clone();
                    path.push(entry.name.clone());
                    if entry.is_dir {
                        stack.push((dir.join(&entry.name), path.clone()));
                    }
                    if entry.is_file && wanted(&entry.name) {
                        found.push(path);
                    }
                }
            }
        }
        Some(glob) => {
            let parts = glob_parts(glob)?;
            // (folder, relative path, index of the next part)
            let mut stack: Vec<(PathBuf, Vec<String>, usize)> = vec![(root.to_path_buf(), Vec::new(), 0)];
            while let Some((dir, rel, index)) = stack.pop() {
                let last = index + 1 == parts.len();
                match &parts[index] {
                    Part::Anywhere => {
                        stack.push((dir.clone(), rel.clone(), index + 1)); // (zero folders)
                        for entry in entries(&dir, &|_| false)? {
                            if entry.is_dir {
                                let mut path = rel.clone();
                                path.push(entry.name.clone());
                                stack.push((dir.join(&entry.name), path, index));
                            }
                        }
                    }
                    Part::Name(name) => {
                        let hit = entries(&dir, &|n| n == name)?.into_iter().find(|e| &e.name == name);
                        let Some(entry) = hit else {
                            // (a name that isn't there in that case: a case-insensitive disk may still have it)
                            if fs::symlink_metadata(dir.join(name)).is_ok() {
                                return None;
                            }
                            continue;
                        };
                        let mut path = rel.clone();
                        path.push(entry.name.clone());
                        if last {
                            if entry.is_file {
                                found.push(path);
                            }
                        } else if entry.is_dir {
                            stack.push((dir.join(&entry.name), path, index + 1));
                        }
                    }
                    Part::Wild(pattern) => {
                        let matches = |n: &str| wild(pattern, &n.chars().collect::<Vec<_>>());
                        for entry in entries(&dir, &matches)? {
                            if !matches(&entry.name) {
                                continue;
                            }
                            let mut path = rel.clone();
                            path.push(entry.name.clone());
                            if last {
                                if entry.is_file {
                                    found.push(path);
                                }
                            } else if entry.is_dir {
                                stack.push((dir.join(&entry.name), path, index + 1));
                            }
                        }
                    }
                }
            }
        }
    }
    Some(found)
}

/// ForkEngine.search.
pub fn search_code(root: &str, arguments: &Value) -> Option<String> {
    if !only(arguments, &["pattern", "glob"]) {
        return None;
    }
    let pattern = text(arguments, "pattern")??;
    let glob = text(arguments, "glob")?.unwrap_or("");
    let root = project_root(root)?;
    let pattern = python_pattern(pattern)?;
    let glob = if glob.is_empty() { None } else { Some(path_glob(glob)?) };
    let mut files = candidates(&root, glob.as_deref())?;
    // sorted(): by path, component by component
    files.sort_by(|a, b| a.iter().cmp(b.iter()));
    files.dedup();
    let mut hits: Vec<String> = Vec::new();
    for rel in files {
        if rel.iter().any(|part| left_out(part)) {
            continue;
        }
        let path = rel.iter().fold(root.clone(), |p, part| p.join(part));
        if fs::metadata(&path).ok()?.len() > SEARCH_LIMIT {
            return None;
        }
        let content = read_text(&path)?;
        for (number, line) in splitlines(&content).into_iter().enumerate() {
            let found = match &pattern {
                Pattern::Literal(wanted) => line.contains(wanted.as_str()),
                Pattern::Regex(regex, sensitive) => {
                    if *sensitive && !line.is_ascii() {
                        return None;
                    }
                    regex.is_match(line)
                }
            };
            if found {
                let stripped: String = py_strip(line).chars().take(160).collect();
                hits.push(format!("{}:{}: {}", rel.join("/"), number + 1, stripped));
                if hits.len() >= 80 {
                    hits.push("... (more matches; narrow the pattern)".to_string());
                    return Some(hits.join("\n"));
                }
            }
        }
    }
    Some(if hits.is_empty() { "no matches".to_string() } else { hits.join("\n") })
}

// ------------------------------------------------------------------------------------------------- list_functions

/// ForkEngine.list_functions.
pub fn list_functions(db: &Connection, project: &Project, arguments: &Value) -> Option<String> {
    let status = match arguments.get("status") {
        None => "open",
        Some(Value::String(s)) => s.as_str(),
        _ => return None,
    };
    let limit = match arguments.get("limit") {
        None => 40,
        Some(v) => integer(v)?,
    };
    let filter = match status {
        "open" => "status='open'",
        "matched" => "status='matched'",
        "all" => "1",
        _ => return None, // (the app's error)
    };
    let sql = format!(
        "SELECT name, unit, n_insns, status, best_score FROM functions WHERE project_id=? AND {filter} ORDER BY n_insns LIMIT ?"
    );
    let found = rows(db, &sql, &[&project.id, &limit.clamp(1, 200)])?;
    if found.is_empty() {
        return Some("none".to_string());
    }
    let mut lines = Vec::new();
    for r in &found {
        let (Py::Str(name), Py::Str(unit), Py::Int(n_insns)) = (field(r, "name")?, field(r, "unit")?, field(r, "n_insns")?)
        else {
            return None; // (a missing unit or count: Python's own error)
        };
        let tail = if matches!(field(r, "status")?, Py::Str(s) if s == "matched") {
            "matched".to_string()
        } else {
            match field(r, "best_score")? {
                Py::None => "new".to_string(),
                score @ (Py::Int(_) | Py::Float(_)) => format!("best {}", score.str()),
                _ => return None,
            }
        };
        lines.push(format!("{name:<40} {unit:<36} {n_insns:>5} insns  {tail}"));
    }
    Some(lines.join("\n"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splitlines_breaks_where_python_does() {
        assert_eq!(splitlines("a\nb\r\nc\rd\n"), vec!["a", "b", "c", "d"]);
        assert_eq!(splitlines("x\u{0b}y\u{0c}z\u{1c}\u{2028}w"), vec!["x", "y", "z", "", "w"]);
        assert!(splitlines("").is_empty());
        assert_eq!(splitlines("\n\nx"), vec!["", "", "x"]);
    }

    #[test]
    fn strip_follows_pythons_whitespace() {
        assert_eq!(py_strip("\u{1f}  x\u{a0}\t"), "x");
        assert_eq!(py_strip("\u{200b}x"), "\u{200b}x");
    }

    fn matches(pattern: &str, line: &str) -> Option<bool> {
        match python_pattern(pattern)? {
            Pattern::Literal(text) => Some(line.contains(&text)),
            Pattern::Regex(regex, _) => Some(regex.is_match(line)),
        }
    }

    #[test]
    fn patterns_in_the_subset_mean_what_python_means() {
        assert_eq!(matches("foo\\(", "x foo(1)"), Some(true));
        assert_eq!(matches("func(", "call func(1)"), Some(true)); // (unbalanced: the text itself)
        assert_eq!(matches("func(", "call func"), Some(false));
        assert_eq!(matches("a{2}", "caab"), Some(true));
        assert_eq!(matches("struct Foo {", "struct Foo {"), Some(true)); // (a `{` that repeats nothing is itself)
        assert_eq!(matches("[A-Z_]+\\d", "abc FOO_1"), Some(true));
        assert_eq!(matches("^\\s*#define", "  #define X"), Some(true));
        assert_eq!(matches("a|b", "xbx"), Some(true));
        assert_eq!(matches("[]x]", "]"), Some(true));
        assert_eq!(matches("[a-", "x[a-"), Some(true)); // (unterminated set: the text itself)
    }

    #[test]
    fn patterns_outside_the_subset_are_left_to_python() {
        for pattern in ["*x", "a**", "a*+", "(?i)x", "(?=x)", "\\1", "a{,3}", "(a)\\2", "\\n", "[[:alpha:]]", "[a&&b]", "x{3,2}", "^*"] {
            assert!(python_pattern(pattern).is_none(), "{pattern}");
        }
    }

    #[test]
    fn globs_are_made_into_pathlib_patterns() {
        assert_eq!(path_glob("src/**.cpp").as_deref(), Some("src/**/*.cpp"));
        assert_eq!(path_glob("src**/x.h").as_deref(), Some("src*/**/x.h"));
        assert_eq!(path_glob("/include/**/*.h").as_deref(), Some("include/**/*.h"));
        assert!(wild(&"*.c".chars().collect::<Vec<_>>(), &".c".chars().collect::<Vec<_>>()));
        assert!(!wild(&"a?.c".chars().collect::<Vec<_>>(), &"a.c".chars().collect::<Vec<_>>()));
    }
}
