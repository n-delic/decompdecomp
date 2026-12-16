//! A donor's C made into a look-alike's: `twins._declared(header_a, header_b, names, a_name) +
//! twins.apply(source, names)`, answered by the similarity worker (`put_header`, `donor_source`).
//!
//! Headers are large (a game with debug symbols has hundreds of KB) and the same for every trial of a
//! pass, so the worker keeps a few by digest and indexes each once: which declaration line first names
//! each identifier, and every identifier the header mentions. A trial then sends only its C and names.
//! Python's `twins.apply`/`_declared` stay as the fallback and the reference (tests/test_donor_source_rust.py).

use regex::{Captures, Regex};
use std::collections::{HashMap, HashSet, VecDeque};

const KEPT_HEADERS: usize = 16;

fn word_only(name: &str) -> bool {
    !name.is_empty() && name.chars().all(|c| c.is_alphanumeric() || c == '_')
}

fn words() -> &'static Regex {
    static RE: std::sync::OnceLock<Regex> = std::sync::OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\w+").unwrap())
}

fn mentions(text: &str, name: &str) -> bool {
    cached(format!(r"\b{}\b", regex::escape(name))).is_some_and(|re| re.is_match(text))
}

pub struct Header {
    text: String,
    /// identifier -> the first declaration line (stripped) that names it
    decl: HashMap<String, String>,
    tokens: HashSet<String>,
}

fn declaration(line: &str) -> Option<&str> {
    let s = line.trim();
    (s.ends_with(';') && !line.contains('{') && !s.starts_with('#') && !s.starts_with("//") && !s.starts_with("/*"))
        .then_some(s)
}

impl Header {
    pub fn new(text: String) -> Self {
        let mut decl = HashMap::new();
        let mut tokens = HashSet::new();
        for line in text.lines() {
            let found = declaration(line);
            for m in words().find_iter(line) {
                tokens.insert(m.as_str().to_string());
                if let Some(s) = found {
                    decl.entry(m.as_str().to_string()).or_insert_with(|| s.to_string());
                }
            }
        }
        Header { text, decl, tokens }
    }

    fn names(&self, name: &str) -> bool {
        if word_only(name) {
            self.tokens.contains(name)
        } else {
            mentions(&self.text, name)
        }
    }

    fn declaration_of(&self, name: &str) -> Option<String> {
        if word_only(name) {
            return self.decl.get(name).cloned();
        }
        self.text
            .lines()
            .find(|ln| declaration(ln).is_some() && mentions(ln, name))
            .map(|ln| ln.trim().to_string())
    }
}

#[derive(Default)]
pub struct Headers {
    kept: HashMap<String, Header>,
    order: VecDeque<String>,
}

impl Headers {
    pub fn put(&mut self, digest: String, text: String) {
        if self.kept.contains_key(&digest) {
            return;
        }
        if self.order.len() >= KEPT_HEADERS {
            if let Some(old) = self.order.pop_front() {
                self.kept.remove(&old);
            }
        }
        self.kept.insert(digest.clone(), Header::new(text));
        self.order.push_back(digest);
    }

    pub fn get(&self, digest: &str) -> Option<&Header> {
        self.kept.get(digest)
    }
}

/// `twins._declared`.
pub fn declared(a: &Header, b: &Header, names: &[(String, String)], a_name: &str) -> String {
    let mut decls = Vec::new();
    for (old, new) in names {
        if old == a_name || b.names(new) {
            continue;
        }
        if let Some(line) = a.declaration_of(old) {
            decls.push(apply(&line, &[(old.clone(), new.clone())]));
        }
    }
    if decls.is_empty() {
        String::new()
    } else {
        decls.join("\n") + "\n"
    }
}

/// Compiled patterns, kept: a pass builds thousands of trials over the same few hundred names, and compiling
/// a Unicode pattern costs more than running it.
fn cached(pattern: String) -> Option<Regex> {
    use std::cell::RefCell;
    thread_local! {
        static KEPT: RefCell<HashMap<String, Option<Regex>>> = RefCell::new(HashMap::new());
    }
    KEPT.with(|kept| {
        let mut kept = kept.borrow_mut();
        if kept.len() > 20_000 {
            kept.clear();
        }
        kept.entry(pattern.clone()).or_insert_with(|| Regex::new(&pattern).ok()).clone()
    })
}

fn object_decl(name: &str) -> Regex {
    cached(format!(
        r"(?m)^[ \t]*extern[ \t]+(?P<type>[A-Za-z_][\w \t]*?[ \t*]+?){}(?P<array>(?:\[[^\]\n]*\])?)[ \t]*;[ \t]*\n?",
        regex::escape(name)
    ))
    .expect("object declaration pattern")
}

fn spaced(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

struct Decl {
    kind: String,
    array: String,
}

fn find_decl(source: &str, name: &str) -> Option<Decl> {
    object_decl(name).captures(source).map(|c| Decl {
        kind: c.name("type").map_or("", |m| m.as_str()).to_string(),
        array: c.name("array").map_or("", |m| m.as_str()).to_string(),
    })
}

/// `twins._merged`.
fn merged(source: &str, names: &[(String, String)]) -> (String, Vec<(String, String)>) {
    let mut declared: Vec<(String, Vec<(String, Decl)>)> = Vec::new();
    for (old, new) in names {
        if old == new {
            continue;
        }
        if let Some(found) = find_decl(source, old) {
            match declared.iter_mut().find(|(n, _)| n == new) {
                Some((_, olds)) => olds.push((old.clone(), found)),
                None => declared.push((new.clone(), vec![(old.clone(), found)])),
            }
        }
    }
    let keys: HashSet<&str> = names.iter().map(|(o, _)| o.as_str()).collect();
    let mut casts: Vec<(String, String)> = Vec::new();
    for (new, mut olds) in declared {
        let mut kept = if keys.contains(new.as_str()) { None } else { find_decl(source, &new) };
        if kept.is_none() {
            let (_, first) = olds.remove(0);
            kept = Some(first);
        }
        let kept = kept.unwrap();
        for (old, found) in olds {
            let kind = spaced(&found.kind);
            if kind == spaced(&kept.kind) && found.array == kept.array {
                continue; // declared alike: C takes the repeated declaration
            }
            if found.array.matches('[').count() > 1 {
                continue;
            }
            let cast = if found.array.is_empty() {
                format!("(*({kind} *) &{new})")
            } else {
                format!("(({kind} *) {new})")
            };
            match casts.iter_mut().find(|(o, _)| *o == old) {
                Some(entry) => entry.1 = cast,
                None => casts.push((old, cast)),
            }
        }
    }
    let mut source = source.to_string();
    for (old, _) in &casts {
        source = object_decl(old).replace_all(&source, "").into_owned();
    }
    let mut out = names.to_vec();
    for (old, cast) in casts {
        if let Some(entry) = out.iter_mut().find(|(o, _)| *o == old) {
            entry.1 = cast;
        }
    }
    (source, out)
}

/// `twins.apply`: rename identifiers all at once.
pub fn apply(source: &str, names: &[(String, String)]) -> String {
    if names.is_empty() {
        return source.to_string();
    }
    let (source, names) = merged(source, names);
    let mut order: Vec<&(String, String)> = names.iter().collect();
    order.sort_by_key(|(o, _)| std::cmp::Reverse(o.chars().count())); // stable, as Python's sorted
    let pattern = format!(
        r"\b({})\b",
        order.iter().map(|(o, _)| regex::escape(o)).collect::<Vec<_>>().join("|")
    );
    let Some(re) = cached(pattern) else {
        return source;
    };
    let lookup: HashMap<&str, &str> = names.iter().map(|(o, n)| (o.as_str(), n.as_str())).collect();
    re.replace_all(&source, |c: &Captures| lookup[&c[1]].to_string()).into_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pairs(v: &[(&str, &str)]) -> Vec<(String, String)> {
        v.iter().map(|(a, b)| (a.to_string(), b.to_string())).collect()
    }

    #[test]
    fn renames_at_once_and_merges_two_objects() {
        assert_eq!(apply("a(b);", &pairs(&[("a", "b"), ("b", "c")])), "b(c);");
        let src = "extern s32 D_A;\nextern u8 D_B[4];\nvoid f(void) { D_A = D_B[1]; }\n";
        let out = apply(src, &pairs(&[("D_A", "D_X"), ("D_B", "D_X")]));
        assert_eq!(out, "extern s32 D_X;\nvoid f(void) { D_X = ((u8 *) D_X)[1]; }\n");
    }

    #[test]
    fn declares_what_the_other_header_lacks() {
        let a = Header::new("extern Player D_80047000;\n// D_1 here\nextern s32 D_1;\n".into());
        let b = Header::new("extern s32 g_known;\n".into());
        let names = pairs(&[("func_a", "func_b"), ("D_80047000", "g_player"), ("D_1", "g_known")]);
        assert_eq!(declared(&a, &b, &names, "func_a"), "extern Player g_player;\n");
    }
}
