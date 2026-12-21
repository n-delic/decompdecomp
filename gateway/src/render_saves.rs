//! Incremental ROM progress-save renderer (`render-saves` subcommand).
//!
//! Persistent newline-delimited JSON worker over stdin/stdout that handles
//! `saves._render_partial` (for ROM-mode projects, `write_readme=False`) directly
//! from read-only SQLite (`rusqlite` + `flate2` zlib `text_payloads`/`header_blobs`
//! decompression), producing 100% byte-for-byte identical `.c`, `.h`, and
//! `decompdecomp.json` output to Python's `saves._render_partial`.
//!
//! Any unsupported request or unexpected edge case returns
//! `{"id": ..., "ok": false, "fallback": true, "reason": "..."}` so
//! `render_worker.py` falls back seamlessly to `py-render-worker`.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::io::{self, BufRead, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use flate2::read::ZlibDecoder;
use regex::Regex;
use rusqlite::{types::ValueRef, Connection, OpenFlags};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

const FORMAT: i64 = 2;
const RECOVERY_FORMAT: i64 = 3;
const SOURCE_COMPONENT_BYTES: usize = 249;
const SOURCE_PREFIX_BYTES: usize = 80;
const PRIVATE_HEADERS: [&str; 2] = ["exact_match_", "local_source_"];
const SET_ASIDE_META: [&str; 4] = ["asm_code", "not_c", "asm_twin", "verified_assembly"];
const PAYLOAD_CACHE_MAX_BYTES: usize = 32 * 1024 * 1024;
const PAYLOAD_CACHE_MAX_ENTRY: usize = 4 * 1024 * 1024;

static AUTO_NAME: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"^(?:func|D|B|jtbl|L|RO|STR|FLT|DBL|bss|data|sub|gUnknown|unk|off|dword|word|byte|loc)_([0-9A-Fa-f]{1,8})(?:_(?:overlay_[0-9]{3}|ovl_[0-9]{2,3}))?$",
    )
    .unwrap()
});

static EXAMPLE_REVISIONS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\b(?:revision|trial(?:_id)?|candidate)(?:\s+|=)`?([0-9a-f]{16,64})\b").unwrap()
});

static TRIAL_ID_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[0-9a-f]{20}$").unwrap());

// ---------------------------------------------------------------------------
// Ordered Python-compatible JSON value + parser + indent=1 serializer
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, PartialEq)]
enum PyJson {
    Null,
    Bool(bool),
    Int(i64),
    Float(f64),
    /// Exact numeric literal preserved from parsed JSON text (e.g., projects.config / details).
    RawNum(String),
    Str(String),
    Array(Vec<PyJson>),
    Object(Vec<(String, PyJson)>),
}

impl PyJson {
    fn is_truthy(&self) -> bool {
        match self {
            PyJson::Null => false,
            PyJson::Bool(b) => *b,
            PyJson::Int(n) => *n != 0,
            PyJson::Float(f) => *f != 0.0,
            PyJson::RawNum(s) => s.parse::<f64>().map(|f| f != 0.0).unwrap_or(true),
            PyJson::Str(s) => !s.is_empty(),
            PyJson::Array(a) => !a.is_empty(),
            PyJson::Object(o) => !o.is_empty(),
        }
    }

    fn get(&self, key: &str) -> Option<&PyJson> {
        if let PyJson::Object(entries) = self {
            entries.iter().rev().find(|(k, _)| k == key).map(|(_, v)| v)
        } else {
            None
        }
    }

    fn as_str(&self) -> Option<&str> {
        if let PyJson::Str(s) = self {
            Some(s.as_str())
        } else {
            None
        }
    }

    fn as_i64_strict(&self) -> Option<i64> {
        match self {
            PyJson::Int(n) => Some(*n),
            PyJson::RawNum(s) => {
                if !s.contains('.') && !s.contains('e') && !s.contains('E') {
                    s.parse::<i64>().ok()
                } else {
                    None
                }
            }
            _ => None,
        }
    }

    fn as_bool_strict(&self) -> Option<bool> {
        if let PyJson::Bool(b) = self {
            Some(*b)
        } else {
            None
        }
    }

    fn is_object(&self) -> bool {
        matches!(self, PyJson::Object(_))
    }

    fn from_sql(val: ValueRef<'_>) -> Result<PyJson, String> {
        match val {
            ValueRef::Null => Ok(PyJson::Null),
            ValueRef::Integer(n) => Ok(PyJson::Int(n)),
            ValueRef::Real(f) => Ok(PyJson::Float(f)),
            ValueRef::Text(bytes) => {
                let s = std::str::from_utf8(bytes).map_err(|e| format!("invalid utf8: {e}"))?;
                Ok(PyJson::Str(s.to_string()))
            }
            ValueRef::Blob(_) => Err("unexpected blob in metadata column".into()),
        }
    }

    fn parse(input: &str) -> Result<PyJson, String> {
        let mut parser = JsonParser { bytes: input.as_bytes(), pos: 0 };
        let val = parser.parse_value()?;
        parser.skip_ws();
        if parser.pos != parser.bytes.len() {
            return Err("trailing characters in JSON".into());
        }
        Ok(val)
    }

    fn to_indent1(&self) -> String {
        let mut out = String::with_capacity(4096);
        self.write_indent1(&mut out, 0);
        out
    }

    fn write_indent1(&self, out: &mut String, depth: usize) {
        match self {
            PyJson::Null => out.push_str("null"),
            PyJson::Bool(true) => out.push_str("true"),
            PyJson::Bool(false) => out.push_str("false"),
            PyJson::Int(n) => {
                use std::fmt::Write;
                let _ = write!(out, "{n}");
            }
            PyJson::Float(f) => out.push_str(&format_py_float(*f)),
            PyJson::RawNum(s) => out.push_str(s),
            PyJson::Str(s) => write_py_json_string(out, s),
            PyJson::Array(items) => {
                if items.is_empty() {
                    out.push_str("[]");
                    return;
                }
                out.push_str("[\n");
                let child_depth = depth + 1;
                for (i, item) in items.iter().enumerate() {
                    if i > 0 {
                        out.push_str(",\n");
                    }
                    push_spaces(out, child_depth);
                    item.write_indent1(out, child_depth);
                }
                out.push('\n');
                push_spaces(out, depth);
                out.push(']');
            }
            PyJson::Object(entries) => {
                if entries.is_empty() {
                    out.push_str("{}");
                    return;
                }
                out.push_str("{\n");
                let child_depth = depth + 1;
                for (i, (k, v)) in entries.iter().enumerate() {
                    if i > 0 {
                        out.push_str(",\n");
                    }
                    push_spaces(out, child_depth);
                    write_py_json_string(out, k);
                    out.push_str(": ");
                    v.write_indent1(out, child_depth);
                }
                out.push('\n');
                push_spaces(out, depth);
                out.push('}');
            }
        }
    }
}

#[inline]
fn push_spaces(out: &mut String, count: usize) {
    for _ in 0..count {
        out.push(' ');
    }
}

/// Insert or update a key in an ordered object preserving first-insertion position (Python dict semantics).
fn obj_set(entries: &mut Vec<(String, PyJson)>, key: String, val: PyJson) {
    if let Some((_, existing)) = entries.iter_mut().find(|(k, _)| k == &key) {
        *existing = val;
    } else {
        entries.push((key, val));
    }
}

/// Exact Python `json.dumps(s, ensure_ascii=True)` string encoder.
fn write_py_json_string(out: &mut String, s: &str) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {
                use std::fmt::Write;
                let _ = write!(out, "\\u{:04x}", c as u32);
            }
            c if (c as u32) < 0x7f => out.push(c),
            c if (c as u32) <= 0xffff => {
                use std::fmt::Write;
                let _ = write!(out, "\\u{:04x}", c as u32);
            }
            c => {
                use std::fmt::Write;
                let mut buf = [0u16; 2];
                for unit in c.encode_utf16(&mut buf) {
                    let _ = write!(out, "\\u{:04x}", unit);
                }
            }
        }
    }
    out.push('"');
}

/// Format an `f64` identically to Python's `json.dumps(float)`.
fn format_py_float(v: f64) -> String {
    if v.is_nan() {
        return "NaN".to_string();
    }
    if v.is_infinite() {
        return if v.is_sign_negative() { "-Infinity" } else { "Infinity" }.to_string();
    }
    if v == 0.0 {
        return if v.is_sign_negative() { "-0.0" } else { "0.0" }.to_string();
    }
    let abs = v.abs();
    if abs < 1e-4 || abs >= 1e16 {
        let raw = format!("{v:e}");
        if let Some((mantissa, exp_str)) = raw.split_once('e') {
            if let Ok(exp) = exp_str.parse::<i32>() {
                let sign = if exp < 0 { '-' } else { '+' };
                let exp_abs = exp.unsigned_abs();
                return format!("{mantissa}e{sign}{exp_abs:02}");
            }
        }
        return raw;
    }
    let mut s = v.to_string();
    if !s.contains('.') && !s.contains('e') && !s.contains('E') {
        s.push_str(".0");
    }
    s
}

struct JsonParser<'a> {
    bytes: &'a [u8],
    pos: usize,
}

impl<'a> JsonParser<'a> {
    fn skip_ws(&mut self) {
        while self.pos < self.bytes.len() && matches!(self.bytes[self.pos], b' ' | b'\t' | b'\r' | b'\n') {
            self.pos += 1;
        }
    }

    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.pos).copied()
    }

    fn parse_value(&mut self) -> Result<PyJson, String> {
        self.skip_ws();
        match self.peek() {
            Some(b'n') => self.parse_literal(b"null", PyJson::Null),
            Some(b't') => self.parse_literal(b"true", PyJson::Bool(true)),
            Some(b'f') => self.parse_literal(b"false", PyJson::Bool(false)),
            Some(b'"') => Ok(PyJson::Str(self.parse_string()?)),
            Some(b'[') => self.parse_array(),
            Some(b'{') => self.parse_object(),
            Some(b'-' | b'0'..=b'9') => self.parse_number(),
            Some(b) => Err(format!("unexpected byte {b:#x} at {}", self.pos)),
            None => Err("unexpected EOF in JSON".into()),
        }
    }

    fn parse_literal(&mut self, lit: &[u8], val: PyJson) -> Result<PyJson, String> {
        if self.bytes.get(self.pos..self.pos + lit.len()) == Some(lit) {
            self.pos += lit.len();
            Ok(val)
        } else {
            Err(format!("expected literal at {}", self.pos))
        }
    }

    fn parse_string(&mut self) -> Result<String, String> {
        if self.peek() != Some(b'"') {
            return Err("expected '\"'".into());
        }
        self.pos += 1;
        let mut out = String::new();
        while self.pos < self.bytes.len() {
            let b = self.bytes[self.pos];
            if b == b'"' {
                self.pos += 1;
                return Ok(out);
            }
            if b == b'\\' {
                self.pos += 1;
                let esc = *self.bytes.get(self.pos).ok_or("unterminated escape")?;
                self.pos += 1;
                match esc {
                    b'"' => out.push('"'),
                    b'\\' => out.push('\\'),
                    b'/' => out.push('/'),
                    b'b' => out.push('\u{08}'),
                    b'f' => out.push('\u{0c}'),
                    b'n' => out.push('\n'),
                    b'r' => out.push('\r'),
                    b't' => out.push('\t'),
                    b'u' => {
                        let code = self.parse_hex4()?;
                        if (0xD800..=0xDBFF).contains(&code) {
                            if self.bytes.get(self.pos..self.pos + 2) == Some(b"\\u") {
                                self.pos += 2;
                                let low = self.parse_hex4()?;
                                if (0xDC00..=0xDFFF).contains(&low) {
                                    let combined =
                                        0x10000 + (((code as u32 - 0xD800) << 10) | (low as u32 - 0xDC00));
                                    let ch = char::from_u32(combined).ok_or("invalid surrogate pair")?;
                                    out.push(ch);
                                    continue;
                                }
                            }
                            return Err("unpaired high surrogate".into());
                        }
                        let ch = char::from_u32(code as u32).ok_or("invalid unicode escape")?;
                        out.push(ch);
                    }
                    _ => return Err(format!("invalid escape \\{}", esc as char)),
                }
            } else if b < 0x20 {
                return Err("unescaped control character in JSON string".into());
            } else {
                // Copy full UTF-8 run up to next quote, backslash, or control char.
                let start = self.pos;
                while self.pos < self.bytes.len() {
                    let c = self.bytes[self.pos];
                    if c == b'"' || c == b'\\' || c < 0x20 {
                        break;
                    }
                    self.pos += 1;
                }
                let s = std::str::from_utf8(&self.bytes[start..self.pos])
                    .map_err(|_| "invalid utf-8 in JSON string")?;
                out.push_str(s);
            }
        }
        Err("unterminated JSON string".into())
    }

    fn parse_hex4(&mut self) -> Result<u16, String> {
        let slice = self.bytes.get(self.pos..self.pos + 4).ok_or("short \\u escape")?;
        let s = std::str::from_utf8(slice).map_err(|_| "invalid \\u escape")?;
        let val = u16::from_str_radix(s, 16).map_err(|_| "invalid hex in \\u escape")?;
        self.pos += 4;
        Ok(val)
    }

    fn parse_number(&mut self) -> Result<PyJson, String> {
        let start = self.pos;
        if self.peek() == Some(b'-') {
            self.pos += 1;
        }
        match self.peek() {
            Some(b'0') => self.pos += 1,
            Some(b'1'..=b'9') => {
                while matches!(self.peek(), Some(b'0'..=b'9')) {
                    self.pos += 1;
                }
            }
            _ => return Err("invalid number".into()),
        }
        let mut is_float = false;
        if self.peek() == Some(b'.') {
            is_float = true;
            self.pos += 1;
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err("invalid fraction".into());
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
        }
        if matches!(self.peek(), Some(b'e' | b'E')) {
            is_float = true;
            self.pos += 1;
            if matches!(self.peek(), Some(b'+' | b'-')) {
                self.pos += 1;
            }
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err("invalid exponent".into());
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
        }
        let raw = std::str::from_utf8(&self.bytes[start..self.pos]).map_err(|_| "invalid number")?;
        if !is_float {
            if let Ok(n) = raw.parse::<i64>() {
                return Ok(PyJson::Int(n));
            }
            return Ok(PyJson::RawNum(raw.to_string()));
        }
        let f = raw.parse::<f64>().map_err(|_| "invalid float")?;
        Ok(PyJson::Float(f))
    }

    fn parse_array(&mut self) -> Result<PyJson, String> {
        self.pos += 1; // '['
        self.skip_ws();
        let mut items = Vec::new();
        if self.peek() == Some(b']') {
            self.pos += 1;
            return Ok(PyJson::Array(items));
        }
        loop {
            items.push(self.parse_value()?);
            self.skip_ws();
            match self.peek() {
                Some(b',') => self.pos += 1,
                Some(b']') => {
                    self.pos += 1;
                    return Ok(PyJson::Array(items));
                }
                _ => return Err("expected ',' or ']' in array".into()),
            }
        }
    }

    fn parse_object(&mut self) -> Result<PyJson, String> {
        self.pos += 1; // '{'
        self.skip_ws();
        let mut entries: Vec<(String, PyJson)> = Vec::new();
        if self.peek() == Some(b'}') {
            self.pos += 1;
            return Ok(PyJson::Object(entries));
        }
        loop {
            self.skip_ws();
            let key = self.parse_string()?;
            self.skip_ws();
            if self.peek() != Some(b':') {
                return Err("expected ':' in object".into());
            }
            self.pos += 1;
            let val = self.parse_value()?;
            obj_set(&mut entries, key, val);
            self.skip_ws();
            match self.peek() {
                Some(b',') => self.pos += 1,
                Some(b'}') => {
                    self.pos += 1;
                    return Ok(PyJson::Object(entries));
                }
                _ => return Err("expected ',' or '}' in object".into()),
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Content-addressed payload cache (text_payloads & header_blobs)
// ---------------------------------------------------------------------------

struct PayloadCache {
    entries: HashMap<String, String>,
    total_bytes: usize,
}

impl PayloadCache {
    fn new() -> Self {
        Self { entries: HashMap::new(), total_bytes: 0 }
    }

    fn get(&self, hash: &str) -> Option<&str> {
        self.entries.get(hash).map(String::as_str)
    }

    fn insert(&mut self, hash: String, text: String) {
        if text.len() > PAYLOAD_CACHE_MAX_ENTRY || self.entries.contains_key(&hash) {
            return;
        }
        if self.total_bytes + text.len() > PAYLOAD_CACHE_MAX_BYTES {
            self.entries.clear();
            self.total_bytes = 0;
        }
        self.total_bytes += text.len();
        self.entries.insert(hash, text);
    }

    fn unpack_verified(&mut self, hash: &str, compressed: &[u8]) -> Result<String, String> {
        if let Some(cached) = self.get(hash) {
            return Ok(cached.to_string());
        }
        let mut decoder = ZlibDecoder::new(compressed);
        let mut raw = Vec::new();
        decoder.read_to_end(&mut raw).map_err(|e| format!("zlib decompress failed: {e}"))?;
        let actual = sha256_hex(&raw);
        if actual != hash {
            return Err("payload checksum mismatch".into());
        }
        let text = String::from_utf8(raw).map_err(|e| format!("payload utf-8 failed: {e}"))?;
        self.insert(hash.to_string(), text.clone());
        Ok(text)
    }
}

// ---------------------------------------------------------------------------
// Helpers matching saves.py
// ---------------------------------------------------------------------------

fn sha256_hex(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    hex_lower(&digest)
}

fn hex_lower(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0x0f) as usize] as char);
    }
    out
}

fn source_file(name: &str) -> String {
    if name.len() <= SOURCE_COMPONENT_BYTES {
        return format!("{name}.c");
    }
    let bytes = name.as_bytes();
    let mut end = SOURCE_PREFIX_BYTES.min(bytes.len());
    while end > 0 && !name.is_char_boundary(end) {
        end -= 1;
    }
    let prefix = &name[..end];
    let digest = sha256_hex(bytes);
    format!("{prefix}_{digest}.c")
}

fn header_file(unit: &str) -> String {
    if unit.is_empty() {
        "common.h".to_string()
    } else {
        format!("common_{unit}.h")
    }
}

fn source_text(text: &str) -> String {
    if text.ends_with('\n') {
        text.to_string()
    } else {
        let mut s = String::with_capacity(text.len() + 1);
        s.push_str(text);
        s.push('\n');
        s
    }
}

fn open_readonly(path: &Path) -> Result<Connection, String> {
    let conn = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )
    .map_err(|e| format!("open {}: {e}", path.display()))?;
    let _ = conn.busy_timeout(Duration::from_millis(5000));
    Ok(conn)
}

fn table_exists(conn: &Connection, name: &str) -> bool {
    conn.query_row(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?1",
        [name],
        |_| Ok(()),
    )
    .is_ok()
}

fn project_db_path(catalog_path: &Path, pid: i64) -> PathBuf {
    if let Some(parent) = catalog_path.parent() {
        let split = parent.join("project-databases").join(format!("{pid}.sqlite3"));
        if split.is_file() {
            return split;
        }
    }
    catalog_path.to_path_buf()
}

fn read_text_or_blob(
    conn: &Connection,
    val: ValueRef<'_>,
    cache: &mut PayloadCache,
) -> Result<Option<String>, String> {
    match val {
        ValueRef::Null => Ok(None),
        ValueRef::Text(b) => {
            let s = std::str::from_utf8(b).map_err(|e| format!("invalid utf-8: {e}"))?;
            Ok(Some(s.to_string()))
        }
        ValueRef::Blob(b) => {
            let hash = hex_lower(b);
            if let Some(cached) = cache.get(&hash) {
                return Ok(Some(cached.to_string()));
            }
            let payload: Vec<u8> = conn
                .query_row(
                    "SELECT payload FROM main.text_payloads WHERE hash=?1",
                    [&hash],
                    |r| r.get(0),
                )
                .map_err(|e| format!("missing text_payloads {hash}: {e}"))?;
            let text = cache.unpack_verified(&hash, &payload)?;
            Ok(Some(text))
        }
        _ => Err("unexpected column type for text/blob".into()),
    }
}

/// `saves._next_revision`: one more than the highest of the project's counter (`project_counters`, a row of the
/// project database's settings), its settings' older value and the folder's manifest. The counter was left out, so a
/// save whose folder lagged the database got a lower revision here than in Python.
fn next_revision(store: &Connection, pid: i64, cfg: &PyJson, folder: &Path) -> i64 {
    let mut revision = cfg
        .get("progress_revision")
        .and_then(PyJson::as_i64_strict)
        .filter(|&v| v >= 0)
        .unwrap_or(0);
    let counter: Option<String> = store
        .query_row(
            "SELECT value FROM settings WHERE key=?1",
            [format!("project-progress_revision:{pid}")],
            |r| r.get(0),
        )
        .ok();
    if let Some(stored) = counter
        .and_then(|text| PyJson::parse(&text).ok())
        .and_then(|v| v.as_i64_strict())
        .filter(|&v| v >= 0)
    {
        revision = revision.max(stored);
    }
    if let Ok(text) = std::fs::read_to_string(folder.join("decompdecomp.json")) {
        if let Ok(prev) = PyJson::parse(&text) {
            if let Some(r) = prev.get("revision").and_then(PyJson::as_i64_strict).filter(|&v| v >= 0) {
                revision = revision.max(r);
            }
        }
    }
    revision + 1
}

// ---------------------------------------------------------------------------
// Build copies (app/build_copies.py): a full repository's save keeps no copy of a match its build holds as the same
// C. Its manifest entry names the build file (`build`) and the save writes no `src/` file for it. Without this, every
// save of such a game dropped each mark, and every progress commit wrote ~2,000 matches' C back under the lock.
// ---------------------------------------------------------------------------

static SYNC_WRAP: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"\A#include "decompdecomp_sync_[0-9a-f]+\.h"\n#line 1 "func\.c"\n"#).unwrap()
});
static SYNC_HEADER: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#""decompdecomp_sync_[0-9a-f]+\.h""#).unwrap());

/// (root, name, build path, file mtime ns, file size, matched_at, stored matched_source) -> same C.
type SameKey = (PathBuf, String, String, i128, u64, Option<String>, Vec<u8>);
static SAME_CACHE: LazyLock<std::sync::Mutex<HashMap<SameKey, bool>>> =
    LazyLock::new(|| std::sync::Mutex::new(HashMap::new()));
const SAME_CACHE_MAX: usize = 200_000;

/// `build_copies.root_of`: the full repository a progress folder is nested in.
fn build_root(folder: &Path) -> Option<PathBuf> {
    if folder.file_name().and_then(|n| n.to_str()) != Some("progress") {
        return None;
    }
    let root = folder.parent()?.to_path_buf();
    let full = root.join("build.json").is_file()
        && root.join("build.py").is_file()
        && root.join("progress").join("decompdecomp.json").is_file();
    full.then_some(root)
}

/// `build_copies.index`: function name -> its file in the build.
fn build_index(root: &Path) -> HashMap<String, String> {
    let mut found = HashMap::new();
    let Ok(text) = std::fs::read_to_string(root.join("build.json")) else { return found };
    let Ok(value) = serde_json::from_str::<Value>(&text) else { return found };
    let Some(functions) = value.get("functions").and_then(Value::as_array) else { return found };
    for item in functions {
        let Some(name) = item.get("name").and_then(Value::as_str) else { continue };
        let c = item.get("c").filter(|v| match v {
            Value::Null | Value::Bool(false) => false,
            Value::String(s) => !s.is_empty(),
            Value::Array(a) => !a.is_empty(),
            Value::Object(o) => !o.is_empty(),
            Value::Number(n) => n.as_f64() != Some(0.0),
            _ => true,
        });
        let relative = match c {
            Some(Value::String(s)) => Some(s.clone()),
            Some(_) => None,
            None => match item.get("seg").filter(|v| !matches!(v, Value::Null | Value::Bool(false)))
                .and_then(|v| v.as_str().filter(|s| !s.is_empty()).map(str::to_string)) {
                Some(seg) => Some(format!("src/{seg}/{name}.c")),
                None => None,
            },
        };
        if let Some(relative) = relative {
            if relative.starts_with("src/") && !relative.split('/').any(|part| part == "..") {
                found.insert(name.to_string(), relative);
            }
        }
    }
    found
}

/// `build_copies.read` with `strip`: the project's C of a build file.
fn build_text(root: &Path, relative: &str) -> Option<String> {
    let parts: Vec<&str> = relative.split('/').collect();
    if parts.first() != Some(&"src") || parts.iter().any(|p| *p == ".." || p.is_empty()) || relative.contains('\\') {
        return None;
    }
    let text = std::fs::read_to_string(root.join(relative)).ok()?;
    let unwrapped = SYNC_WRAP.replace(&text, "");
    Some(SYNC_HEADER.replace_all(&unwrapped, "\"context.h\"").into_owned())
}

/// `build_copies.in_build`: matched function name -> its build path, for each match the build holds unchanged.
fn build_copies(
    store: &Connection,
    pid: i64,
    folder: &Path,
    cache: &mut PayloadCache,
) -> Result<HashMap<String, String>, String> {
    let mut held = HashMap::new();
    let Some(root) = build_root(folder) else { return Ok(held) };
    let files = build_index(&root);
    if files.is_empty() {
        return Ok(held);
    }
    let mut stmt = store
        .prepare(
            "SELECT name, matched_at, matched_source FROM main.functions WHERE project_id=?1 \
             AND status='matched' AND matched_source IS NOT NULL AND matched_source != ''",
        )
        .map_err(|e| format!("build copies query: {e}"))?;
    let mut rows = stmt.query([pid]).map_err(|e| format!("build copies exec: {e}"))?;
    while let Some(r) = rows.next().map_err(|e| e.to_string())? {
        let name: String = r.get(0).map_err(|e| e.to_string())?;
        let Some(relative) = files.get(&name) else { continue };
        let Ok(info) = std::fs::metadata(root.join(relative)) else { continue };
        let mtime = info
            .modified()
            .ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map_or(0, |d| d.as_nanos() as i128);
        let matched_at: Option<String> = match r.get_ref(1).map_err(|e| e.to_string())? {
            ValueRef::Null => None,
            ValueRef::Integer(v) => Some(v.to_string()),
            ValueRef::Real(v) => Some(v.to_string()),
            ValueRef::Text(b) | ValueRef::Blob(b) => Some(String::from_utf8_lossy(b).into_owned()),
        };
        let raw = r.get_ref(2).map_err(|e| e.to_string())?;
        let stored = match raw {
            ValueRef::Text(b) | ValueRef::Blob(b) => b.to_vec(),
            _ => Vec::new(),
        };
        let key: SameKey = (root.clone(), name.clone(), relative.clone(), mtime, info.len(), matched_at, stored);
        let known = SAME_CACHE.lock().ok().and_then(|c| c.get(&key).copied());
        let same = match known {
            Some(v) => v,
            None => {
                let source = read_text_or_blob(store, raw, cache)?;
                let value = match (build_text(&root, relative), source) {
                    (Some(b), Some(s)) => b.trim_end_matches('\n') == s.trim_end_matches('\n'),
                    _ => false,
                };
                if let Ok(mut c) = SAME_CACHE.lock() {
                    if c.len() > SAME_CACHE_MAX {
                        c.clear();
                    }
                    c.insert(key, value);
                }
                value
            }
        };
        if same {
            held.insert(name, relative.clone());
        }
    }
    Ok(held)
}

fn gone_flag(meta: Option<&str>) -> bool {
    let Some(raw) = meta else { return false };
    if !raw.contains("gone") {
        return false;
    }
    match PyJson::parse(raw) {
        Ok(obj) => obj.get("gone").is_some_and(PyJson::is_truthy),
        Err(_) => false,
    }
}

// ---------------------------------------------------------------------------
// Core render_partial implementation
// ---------------------------------------------------------------------------

struct FnMetaRow {
    name: String,
    unit: String,
    vram: Option<i64>,
    size: Option<i64>,
    status: String,
    matched_agent_id: Option<i64>,
    best_score: Option<i64>,
    best_agent_id: Option<i64>,
    readable: i64,
    meta: Option<String>,
    has_matched: bool,
    has_best: bool,
}

#[derive(Deserialize)]
struct RenderRequest {
    cmd: String,
    #[serde(default)]
    id: Value,
    #[serde(default)]
    slug: String,
    #[serde(default)]
    folder: String,
    #[serde(default)]
    names: Vec<String>,
    #[serde(default)]
    headers: bool,
}

fn render_partial(
    catalog_path: &Path,
    req: &RenderRequest,
    cache: &mut PayloadCache,
) -> Result<(HashMap<String, String>, i64, i64), String> {
    let catalog = open_readonly(catalog_path)?;
    let (pid, cat_name, cat_cfg_raw): (i64, String, String) = catalog
        .query_row(
            "SELECT id, name, config FROM projects WHERE slug=?1",
            [&req.slug],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .map_err(|_| format!("project {} not found", req.slug))?;

    let proj_path = project_db_path(catalog_path, pid);
    let split_conn = if proj_path != catalog_path {
        Some(open_readonly(&proj_path)?)
    } else {
        None
    };
    let store = split_conn.as_ref().unwrap_or(&catalog);

    let (proj_name, cfg_raw): (String, String) = if split_conn.is_some() {
        store
            .query_row(
                "SELECT name, config FROM projects WHERE id=?1",
                [pid],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .map_err(|e| format!("project row missing in split db: {e}"))?
    } else {
        (cat_name, cat_cfg_raw)
    };

    let cfg = PyJson::parse(&cfg_raw)?;
    if !cfg.is_object() {
        return Err("project config is not a JSON object".into());
    }
    if cfg.get("kind").and_then(PyJson::as_str) == Some("fork") {
        return Err("fork project".into());
    }

    // Load agent names from catalog.
    let mut agent_names: HashMap<i64, String> = HashMap::new();
    {
        let mut stmt = catalog
            .prepare("SELECT id, name FROM agents")
            .map_err(|e| format!("agents query: {e}"))?;
        let rows = stmt
            .query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?)))
            .map_err(|e| format!("agents map: {e}"))?;
        for row in rows {
            let (id, name) = row.map_err(|e| format!("agent row: {e}"))?;
            agent_names.insert(id, name);
        }
    }

    // Load function metadata rows ordered by vram (SQLite puts NULLs first, matching Python).
    let mut fn_rows: Vec<FnMetaRow> = Vec::new();
    {
        let mut stmt = store
            .prepare(
                "SELECT r.name, r.unit, r.vram, r.size, r.status, r.matched_agent_id, r.best_score, \
                 r.best_agent_id, r.readable, r.meta, \
                 CASE WHEN r.matched_source IS NOT NULL AND r.matched_source != '' THEN 1 ELSE 0 END AS has_matched, \
                 CASE WHEN r.best_source IS NOT NULL AND r.best_source != '' THEN 1 ELSE 0 END AS has_best \
                 FROM main.functions r WHERE r.project_id=?1 ORDER BY r.vram",
            )
            .map_err(|e| format!("functions query: {e}"))?;
        let rows = stmt
            .query_map([pid], |r| {
                Ok(FnMetaRow {
                    name: r.get(0)?,
                    unit: r.get::<_, Option<String>>(1)?.unwrap_or_default(),
                    vram: r.get(2)?,
                    size: r.get(3)?,
                    status: r.get::<_, Option<String>>(4)?.unwrap_or_default(),
                    matched_agent_id: r.get(5)?,
                    best_score: r.get(6)?,
                    best_agent_id: r.get(7)?,
                    readable: r.get::<_, Option<i64>>(8)?.unwrap_or(0),
                    meta: r.get(9)?,
                    has_matched: r.get::<_, i64>(10)? != 0,
                    has_best: r.get::<_, i64>(11)? != 0,
                })
            })
            .map_err(|e| format!("functions map: {e}"))?;
        for row in rows {
            fn_rows.push(row.map_err(|e| format!("function row: {e}"))?);
        }
    }

    // Matches a full repository's build already holds: listed with `build`, no copy in the save (build_copies).
    let held = build_copies(store, pid, Path::new(&req.folder), cache)?;

    // Build `functions` dict and counts.
    let mut functions_entries: Vec<(String, PyJson)> = Vec::new();
    let mut matched_count: i64 = 0;
    for r in &fn_rows {
        if r.status == "matched" && r.has_matched {
            matched_count += 1;
            let by = r
                .matched_agent_id
                .and_then(|id| agent_names.get(&id))
                .cloned()
                .unwrap_or_default();
            let mut fields = vec![
                ("vram".into(), r.vram.map_or(PyJson::Null, PyJson::Int)),
                ("matched_by".into(), PyJson::Str(by)),
                ("readable".into(), PyJson::Bool(r.readable != 0)),
            ];
            if let Some(relative) = held.get(&r.name) {
                fields.push(("build".into(), PyJson::Str(relative.clone())));
            }
            let entry = PyJson::Object(fields);
            obj_set(&mut functions_entries, r.name.clone(), entry);
        } else if r.has_best && r.best_score.is_some() {
            let by = r
                .best_agent_id
                .and_then(|id| agent_names.get(&id))
                .cloned()
                .unwrap_or_default();
            let entry = PyJson::Object(vec![
                ("vram".into(), r.vram.map_or(PyJson::Null, PyJson::Int)),
                ("best_score".into(), PyJson::Int(r.best_score.unwrap())),
                ("best_by".into(), PyJson::Str(by)),
            ]);
            obj_set(&mut functions_entries, r.name.clone(), entry);
        }
    }
    let best_count: i64 = functions_entries.len() as i64 - matched_count;

    // Units (`_unit_contexts`).
    let has_context_history = table_exists(store, "context_history");
    let mut units: BTreeSet<String> = BTreeSet::new();
    units.insert(String::new());
    {
        let sql = if has_context_history {
            "SELECT DISTINCT unit FROM context_history WHERE project_id=?1 AND unit != ''"
        } else {
            return Err("legacy context_versions table without context_history".into());
        };
        let mut stmt = store.prepare(sql).map_err(|e| format!("units query: {e}"))?;
        let rows = stmt
            .query_map([pid], |r| r.get::<_, String>(0))
            .map_err(|e| format!("units map: {e}"))?;
        for row in rows {
            units.insert(row.map_err(|e| format!("unit row: {e}"))?);
        }
    }

    // Notes (`_note_rows`).
    let mut notes_vec: Vec<PyJson> = Vec::new();
    {
        let mut stmt = store
            .prepare(
                "SELECT n.text, n.created_at, n.score_before, n.score_after, n.handoff_inputs, \
                 n.agent_id, f.name AS fn \
                 FROM notes n LEFT JOIN main.functions f ON f.id=n.function_id \
                 WHERE n.project_id=?1 ORDER BY n.id",
            )
            .map_err(|e| format!("notes query: {e}"))?;
        let mut rows = stmt.query([pid]).map_err(|e| format!("notes exec: {e}"))?;
        while let Some(r) = rows.next().map_err(|e| format!("note next: {e}"))? {
            let text = PyJson::from_sql(r.get_ref(0).map_err(|e| e.to_string())?)?;
            let created_at = PyJson::from_sql(r.get_ref(1).map_err(|e| e.to_string())?)?;
            let score_before = PyJson::from_sql(r.get_ref(2).map_err(|e| e.to_string())?)?;
            let score_after = PyJson::from_sql(r.get_ref(3).map_err(|e| e.to_string())?)?;
            let handoff_inputs = PyJson::from_sql(r.get_ref(4).map_err(|e| e.to_string())?)?;
            let agent_id: Option<i64> = r.get(5).map_err(|e| e.to_string())?;
            let fn_name = PyJson::from_sql(r.get_ref(6).map_err(|e| e.to_string())?)?;
            let by = agent_id
                .and_then(|id| agent_names.get(&id))
                .cloned()
                .unwrap_or_default();
            let mut note_obj = vec![
                ("function".into(), fn_name),
                ("text".into(), text),
                ("by".into(), PyJson::Str(by)),
                ("created_at".into(), created_at),
                ("score_before".into(), score_before),
                ("score_after".into(), score_after),
            ];
            if handoff_inputs.is_truthy() {
                note_obj.push(("handoff_inputs".into(), handoff_inputs));
            }
            notes_vec.push(PyJson::Object(note_obj));
        }
    }

    // Knowledge + knowledge_evidence.
    let mut knowledge_vec: Vec<PyJson> = Vec::new();
    if table_exists(store, "knowledge") {
        let mut stmt = store
            .prepare("SELECT text FROM knowledge WHERE project_id=?1 AND status='accepted' ORDER BY id")
            .map_err(|e| format!("knowledge query: {e}"))?;
        let rows = stmt
            .query_map([pid], |r| r.get::<_, String>(0))
            .map_err(|e| format!("knowledge map: {e}"))?;
        for row in rows {
            knowledge_vec.push(PyJson::Str(row.map_err(|e| e.to_string())?));
        }
    }
    let knowledge_evidence = read_knowledge_evidence(store, pid, &agent_names, cache)?;

    // `headers` map.
    let headers_obj: Vec<(String, PyJson)> = units
        .iter()
        .map(|u| (u.clone(), PyJson::Str(header_file(u))))
        .collect();

    // `function_headers`.
    let mut function_headers: Vec<(String, PyJson)> = Vec::new();
    for r in &fn_rows {
        if PRIVATE_HEADERS.iter().any(|p| r.unit.starts_with(p)) && units.contains(&r.unit) {
            obj_set(&mut function_headers, r.name.clone(), PyJson::Str(r.unit.clone()));
        }
    }

    // `layout`.
    let mut layout_vec: Vec<PyJson> = Vec::new();
    for r in &fn_rows {
        if r.size.unwrap_or(0) > 0 {
            let mut item = vec![
                ("name".into(), PyJson::Str(r.name.clone())),
                ("vram".into(), r.vram.map_or(PyJson::Null, PyJson::Int)),
                ("size".into(), r.size.map_or(PyJson::Null, PyJson::Int)),
                (
                    "status".into(),
                    PyJson::Str(if r.status == "asm" { "asm" } else { "open" }.to_string()),
                ),
            ];
            if gone_flag(r.meta.as_deref()) {
                item.push(("gone".into(), PyJson::Bool(true)));
            }
            layout_vec.push(PyJson::Object(item));
        }
    }

    // `symbols` (`layout_symbols`).
    let symbols_vec = read_layout_symbols(store, pid)?;

    // `global_types` & `global_descriptions`.
    let mut global_types: Vec<PyJson> = Vec::new();
    {
        let mut stmt = store
            .prepare(
                "SELECT address, c_type, type_source FROM symbols \
                 WHERE project_id=?1 AND c_type IS NOT NULL AND kind<>'func' \
                 GROUP BY address ORDER BY address",
            )
            .map_err(|e| format!("global_types query: {e}"))?;
        let mut rows = stmt.query([pid]).map_err(|e| format!("global_types exec: {e}"))?;
        while let Some(r) = rows.next().map_err(|e| e.to_string())? {
            let addr = PyJson::from_sql(r.get_ref(0).map_err(|e| e.to_string())?)?;
            let c_type = PyJson::from_sql(r.get_ref(1).map_err(|e| e.to_string())?)?;
            let src: Option<String> = r.get(2).map_err(|e| e.to_string())?;
            global_types.push(PyJson::Object(vec![
                ("address".into(), addr),
                ("type".into(), c_type),
                ("source".into(), PyJson::Str(src.unwrap_or_default())),
            ]));
        }
    }
    let mut global_descriptions: Vec<PyJson> = Vec::new();
    {
        let mut stmt = store
            .prepare(
                "SELECT address, description, polished FROM symbols \
                 WHERE project_id=?1 AND (description IS NOT NULL OR polished=1) AND kind<>'func' \
                 GROUP BY address ORDER BY address",
            )
            .map_err(|e| format!("global_descriptions query: {e}"))?;
        let mut rows = stmt.query([pid]).map_err(|e| format!("global_descriptions exec: {e}"))?;
        while let Some(r) = rows.next().map_err(|e| e.to_string())? {
            let addr = PyJson::from_sql(r.get_ref(0).map_err(|e| e.to_string())?)?;
            let desc: Option<String> = r.get(1).map_err(|e| e.to_string())?;
            let polished: i64 = r.get::<_, Option<i64>>(2).map_err(|e| e.to_string())?.unwrap_or(0);
            global_descriptions.push(PyJson::Object(vec![
                ("address".into(), addr),
                ("description".into(), PyJson::Str(desc.unwrap_or_default())),
                ("polished".into(), PyJson::Bool(polished != 0)),
            ]));
        }
    }

    // `set_aside`.
    let mut set_aside: Vec<PyJson> = Vec::new();
    for r in &fn_rows {
        if r.status == "asm" {
            let mut item = vec![
                ("name".into(), PyJson::Str(r.name.clone())),
                ("vram".into(), r.vram.map_or(PyJson::Null, PyJson::Int)),
            ];
            let raw_meta = r.meta.as_deref().unwrap_or("{}");
            let parsed_meta = PyJson::parse(if raw_meta.is_empty() { "{}" } else { raw_meta })?;
            if let PyJson::Object(entries) = parsed_meta {
                for (k, v) in entries {
                    if SET_ASIDE_META.contains(&k.as_str()) {
                        obj_set(&mut item, k, v);
                    }
                }
            } else {
                return Err("asm function meta is not an object".into());
            }
            set_aside.push(PyJson::Object(item));
        }
    }

    // `verification` (`match_bundle.portable`).
    let verification = read_verification(store, pid, cache)?;

    // `recovered` (`recovered_saves.records`).
    let recovered = read_recovered(store, pid, &fn_rows)?;

    // Assemble joined manifest in exact `manifest_text(manifest)` key order!
    let folder = Path::new(&req.folder);
    let rev = next_revision(store, pid, &cfg, folder);
    let saved_at = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64();
    let format_ver = if !recovered.is_empty() { RECOVERY_FORMAT } else { FORMAT };

    let rom_obj = match cfg.get("rom") {
        Some(v) if v.is_object() => v,
        None => &PyJson::Object(vec![]),
        Some(_) => return Err("cfg.rom is not an object".into()),
    };
    let game_obj = PyJson::Object(vec![
        ("sha1".into(), rom_obj.get("sha1").cloned().unwrap_or(PyJson::Null)),
        ("file".into(), rom_obj.get("file").cloned().unwrap_or(PyJson::Null)),
    ]);

    let or_empty_list = |key: &str| -> PyJson {
        match cfg.get(key) {
            Some(v) if v.is_truthy() => v.clone(),
            _ => PyJson::Array(vec![]),
        }
    };
    let or_empty_obj = |key: &str| -> PyJson {
        match cfg.get(key) {
            Some(v) if v.is_truthy() => v.clone(),
            _ => PyJson::Object(vec![]),
        }
    };
    let or_empty_str = |key: &str| -> PyJson {
        match cfg.get(key) {
            Some(v) if v.is_truthy() => v.clone(),
            _ => PyJson::Str(String::new()),
        }
    };

    let mut body: Vec<(String, PyJson)> = vec![
        ("format".into(), PyJson::Int(format_ver)),
        ("saved_at".into(), PyJson::Float(saved_at)),
        ("revision".into(), PyJson::Int(rev)),
        ("title".into(), PyJson::Str(proj_name)),
        ("platform".into(), cfg.get("platform").cloned().unwrap_or(PyJson::Null)),
        ("game".into(), game_obj),
        ("compiler".into(), cfg.get("compiler").cloned().unwrap_or(PyJson::Null)),
        ("compiler_ranges".into(), or_empty_list("compiler_ranges")),
        ("function_compilers".into(), or_empty_obj("function_compilers")),
        ("instructions".into(), or_empty_str("instructions")),
        ("knowledge".into(), PyJson::Array(knowledge_vec)),
    ];
    if !knowledge_evidence.is_empty() {
        body.push(("knowledge_evidence".into(), PyJson::Object(knowledge_evidence)));
    }
    body.push(("claim_order".into(), or_empty_str("claim_order")));
    body.push(("priority".into(), or_empty_list("priority")));
    body.push(("auto_compiler".into(), cfg.get("auto_compiler").cloned().unwrap_or(PyJson::Null)));
    body.push(("released".into(), cfg.get("released").cloned().unwrap_or(PyJson::Null)));
    body.push((
        "knowledge_auto".into(),
        PyJson::Bool(cfg.get("knowledge_auto").is_some_and(PyJson::is_truthy)),
    ));
    body.push((
        "project_folder".into(),
        PyJson::Bool(cfg.get("project_layout").is_some_and(PyJson::is_truthy)),
    ));
    body.push(("headers".into(), PyJson::Object(headers_obj)));
    body.push(("functions".into(), PyJson::Object(functions_entries)));
    body.push(("function_headers".into(), PyJson::Object(function_headers)));
    body.push(("layout".into(), PyJson::Array(layout_vec)));
    body.push(("symbols".into(), PyJson::Array(symbols_vec)));
    body.push(("global_types".into(), PyJson::Array(global_types)));
    if !global_descriptions.is_empty() {
        body.push(("global_descriptions".into(), PyJson::Array(global_descriptions)));
    }
    body.push(("set_aside".into(), PyJson::Array(set_aside)));
    if !recovered.is_empty() {
        body.push(("recovered".into(), PyJson::Array(recovered)));
    }
    // SIDE_FILES always appended last in manifest_text(manifest): "notes", "verification".
    body.push(("notes".into(), PyJson::Array(notes_vec)));
    body.push(("verification".into(), PyJson::Object(verification)));

    let mut manifest_str = PyJson::Object(body).to_indent1();
    manifest_str.push('\n');

    let mut files: HashMap<String, String> = HashMap::new();
    files.insert("decompdecomp.json".to_string(), manifest_str);

    // Optional headers (`headers=True`).
    if req.headers {
        let header_map = read_latest_headers(store, pid, &units, cache)?;
        for unit in &units {
            let text = header_map.get(unit).cloned().unwrap_or_default();
            files.insert(format!("include/{}", header_file(unit)), text);
        }
    }

    // Selected function source files (`names`).
    if !req.names.is_empty() {
        for chunk in req.names.chunks(400) {
            let placeholders = (0..chunk.len())
                .map(|i| format!("?{}", i + 2))
                .collect::<Vec<_>>()
                .join(",");
            let sql = format!(
                "SELECT r.name, r.status, r.best_score, r.matched_source, r.best_source, \
                 CASE WHEN r.matched_source IS NOT NULL AND r.matched_source != '' THEN 1 ELSE 0 END AS has_matched, \
                 CASE WHEN r.best_source IS NOT NULL AND r.best_source != '' THEN 1 ELSE 0 END AS has_best \
                 FROM main.functions r WHERE r.project_id=?1 AND r.name IN ({placeholders})"
            );
            let mut stmt = store.prepare(&sql).map_err(|e| format!("selected fns query: {e}"))?;
            let mut params: Vec<&dyn rusqlite::ToSql> = Vec::with_capacity(chunk.len() + 1);
            params.push(&pid);
            for name in chunk {
                params.push(name);
            }
            let mut rows = stmt
                .query(rusqlite::params_from_iter(params))
                .map_err(|e| format!("selected fns exec: {e}"))?;
            while let Some(r) = rows.next().map_err(|e| e.to_string())? {
                let name: String = r.get(0).map_err(|e| e.to_string())?;
                let status: String = r.get::<_, Option<String>>(1).map_err(|e| e.to_string())?.unwrap_or_default();
                let best_score: Option<i64> = r.get(2).map_err(|e| e.to_string())?;
                let has_matched: bool = r.get::<_, i64>(5).map_err(|e| e.to_string())? != 0;
                let has_best: bool = r.get::<_, i64>(6).map_err(|e| e.to_string())? != 0;
                if status == "matched" && has_matched && held.contains_key(&name) {
                    // (the build holds it: no copy in the save, as `saves._source_files`)
                } else if status == "matched" && has_matched {
                    let src = read_text_or_blob(store, r.get_ref(3).map_err(|e| e.to_string())?, cache)?
                        .ok_or("matched_source unexpectedly null")?;
                    files.insert(format!("src/{}", source_file(&name)), source_text(&src));
                } else if has_best && best_score.is_some() {
                    let src = read_text_or_blob(store, r.get_ref(4).map_err(|e| e.to_string())?, cache)?
                        .ok_or("best_source unexpectedly null")?;
                    files.insert(format!("best/{}", source_file(&name)), source_text(&src));
                }
            }
        }
    }

    Ok((files, matched_count, best_count))
}

fn read_layout_symbols(store: &Connection, pid: i64) -> Result<Vec<PyJson>, String> {
    struct SymRow {
        name: String,
        address: PyJson,
        size: PyJson,
        kind: PyJson,
    }
    let mut out: Vec<SymRow> = Vec::new();
    {
        let mut stmt = store
            .prepare("SELECT name, address, size, kind FROM symbols WHERE project_id=?1")
            .map_err(|e| format!("symbols query: {e}"))?;
        let mut rows = stmt.query([pid]).map_err(|e| format!("symbols exec: {e}"))?;
        while let Some(r) = rows.next().map_err(|e| e.to_string())? {
            let name: String = r.get(0).map_err(|e| e.to_string())?;
            if AUTO_NAME.is_match(&name) {
                continue;
            }
            out.push(SymRow {
                name,
                address: PyJson::from_sql(r.get_ref(1).map_err(|e| e.to_string())?)?,
                size: PyJson::from_sql(r.get_ref(2).map_err(|e| e.to_string())?)?,
                kind: PyJson::from_sql(r.get_ref(3).map_err(|e| e.to_string())?)?,
            });
        }
    }
    if out.is_empty() {
        return Ok(vec![]);
    }
    let out_names: HashSet<&str> = out.iter().map(|s| s.name.as_str()).collect();
    let mut twins: HashMap<String, String> = HashMap::new();
    {
        let mut stmt = store
            .prepare(
                "SELECT name, unit FROM main.functions WHERE project_id=?1 AND vram IN \
                 (SELECT vram FROM main.functions WHERE project_id=?1 GROUP BY vram HAVING COUNT(*) > 1)",
            )
            .map_err(|e| format!("twins query: {e}"))?;
        let mut rows = stmt.query([pid]).map_err(|e| format!("twins exec: {e}"))?;
        while let Some(r) = rows.next().map_err(|e| e.to_string())? {
            let name: String = r.get(0).map_err(|e| e.to_string())?;
            if out_names.contains(name.as_str()) {
                let unit: String = r.get::<_, Option<String>>(1).map_err(|e| e.to_string())?.unwrap_or_default();
                twins.insert(name, unit);
            }
        }
    }
    let mut result = Vec::with_capacity(out.len());
    for sym in out {
        let mut obj = vec![
            ("name".into(), PyJson::Str(sym.name.clone())),
            ("address".into(), sym.address),
            ("size".into(), sym.size),
            ("kind".into(), sym.kind),
        ];
        if let Some(unit) = twins.get(&sym.name) {
            obj.push(("unit".into(), PyJson::Str(unit.clone())));
        }
        result.push(PyJson::Object(obj));
    }
    Ok(result)
}

fn read_knowledge_evidence(
    store: &Connection,
    pid: i64,
    agent_names: &HashMap<i64, String>,
    cache: &mut PayloadCache,
) -> Result<Vec<(String, PyJson)>, String> {
    if !table_exists(store, "knowledge")
        || !table_exists(store, "knowledge_support")
        || !table_exists(store, "knowledge_evidence")
    {
        return Ok(vec![]);
    }
    // Preserve rule insertion order and field insertion order.
    let mut rule_order: Vec<String> = Vec::new();
    let mut rule_map: HashMap<String, Vec<(String, Vec<PyJson>)>> = HashMap::new();

    for (table, field) in [("knowledge_support", "model"), ("knowledge_evidence", "text")] {
        let sql = format!(
            "SELECT k.text AS rule, r.agent_id, r.{field} AS value FROM {table} r \
             JOIN knowledge k ON k.id=r.knowledge_id WHERE k.project_id=?1 AND k.status='accepted' \
             ORDER BY k.id, r.created_at, r.agent_id, r.{field}"
        );
        let mut stmt = store.prepare(&sql).map_err(|e| format!("{table} query: {e}"))?;
        let mut rows = stmt.query([pid]).map_err(|e| format!("{table} exec: {e}"))?;
        while let Some(r) = rows.next().map_err(|e| e.to_string())? {
            let rule: String = r.get(0).map_err(|e| e.to_string())?;
            let agent_id: Option<i64> = r.get(1).map_err(|e| e.to_string())?;
            let value: String = r.get(2).map_err(|e| e.to_string())?;
            let by = agent_id
                .and_then(|id| agent_names.get(&id))
                .filter(|s| !s.is_empty())
                .cloned()
                .unwrap_or_else(|| "restored".to_string());
            let item = PyJson::Object(vec![
                ("by".into(), PyJson::Str(by)),
                ("value".into(), PyJson::Str(value)),
            ]);
            if !rule_map.contains_key(&rule) {
                rule_order.push(rule.clone());
                rule_map.insert(rule.clone(), Vec::new());
            }
            let fields = rule_map.get_mut(&rule).unwrap();
            let list = if let Some((_, existing)) = fields.iter_mut().find(|(k, _)| k == field) {
                existing
            } else {
                fields.push((field.to_string(), Vec::new()));
                &mut fields.last_mut().unwrap().1
            };
            if !list.contains(&item) {
                list.push(item);
            }
        }
    }

    if rule_order.is_empty() {
        return Ok(vec![]);
    }

    // Collect revision references from evidence text.
    let mut rule_refs: HashMap<String, BTreeSet<String>> = HashMap::new();
    let mut all_refs: BTreeSet<String> = BTreeSet::new();
    for rule in &rule_order {
        let mut keys = BTreeSet::new();
        if let Some(fields) = rule_map.get(rule) {
            if let Some((_, items)) = fields.iter().find(|(k, _)| k == "text") {
                for item in items {
                    if let Some(val) = item.get("value").and_then(PyJson::as_str) {
                        for cap in EXAMPLE_REVISIONS.captures_iter(val) {
                            if let Some(m) = cap.get(1) {
                                keys.insert(m.as_str().to_string());
                                all_refs.insert(m.as_str().to_string());
                            }
                        }
                    }
                }
            }
        }
        rule_refs.insert(rule.clone(), keys);
    }

    // Load saved trials from `settings`.
    let mut trials: HashMap<String, PyJson> = HashMap::new();
    if table_exists(store, "settings") {
        let like = format!("knowledge-trials:{pid}:%");
        let mut stmt = store
            .prepare("SELECT value FROM settings WHERE key LIKE ?1")
            .map_err(|e| format!("settings trials query: {e}"))?;
        let mut rows = stmt.query([&like]).map_err(|e| e.to_string())?;
        while let Some(r) = rows.next().map_err(|e| e.to_string())? {
            let raw: String = r.get(0).map_err(|e| e.to_string())?;
            let parsed = PyJson::parse(&raw)?;
            if let PyJson::Array(items) = parsed {
                for item in items {
                    if let Some((tid, cleaned)) = validate_saved_trial(&item) {
                        trials.insert(tid, cleaned);
                    }
                }
            }
        }
    }

    // Load live trial summaries from `compiler_trial_evidence`.
    if !all_refs.is_empty() && table_exists(store, "compiler_trial_evidence") {
        let keys_vec: Vec<String> = all_refs.into_iter().collect();
        let placeholders = (0..keys_vec.len())
            .map(|i| format!("?{}", i + 2))
            .collect::<Vec<_>>()
            .join(",");
        let sql = format!(
            "SELECT t.id, t.record, f.name FROM main.compiler_trial_evidence t \
             JOIN main.functions f ON f.id=t.function_id \
             WHERE t.project_id=?1 AND t.id IN ({placeholders})"
        );
        let mut stmt = store.prepare(&sql).map_err(|e| format!("trial_summaries query: {e}"))?;
        let mut params: Vec<&dyn rusqlite::ToSql> = Vec::with_capacity(keys_vec.len() + 1);
        params.push(&pid);
        for k in &keys_vec {
            params.push(k);
        }
        let mut rows = stmt
            .query(rusqlite::params_from_iter(params))
            .map_err(|e| format!("trial_summaries exec: {e}"))?;
        while let Some(r) = rows.next().map_err(|e| e.to_string())? {
            let tid: String = r.get(0).map_err(|e| e.to_string())?;
            let record_raw = read_text_or_blob(store, r.get_ref(1).map_err(|e| e.to_string())?, cache)?
                .ok_or("null compiler_trial_evidence record")?;
            let fn_name: String = r.get(2).map_err(|e| e.to_string())?;
            let record = PyJson::parse(&record_raw)?;
            if let Some(res) = record.get("result") {
                if res.is_object() {
                    let summary = PyJson::Object(vec![
                        ("id".into(), PyJson::Str(tid.clone())),
                        ("function".into(), PyJson::Str(fn_name)),
                        ("compiler".into(), record.get("compiler").cloned().unwrap_or(PyJson::Null)),
                        ("flags".into(), record.get("flags").cloned().unwrap_or(PyJson::Null)),
                        ("score".into(), res.get("score").cloned().unwrap_or(PyJson::Null)),
                        ("exact".into(), PyJson::Bool(res.get("exact").and_then(PyJson::as_bool_strict) == Some(true))),
                    ]);
                    trials.insert(tid, summary);
                }
            }
        }
    }

    let mut result = Vec::with_capacity(rule_order.len());
    for rule in rule_order {
        let mut obj: Vec<(String, PyJson)> = rule_map
            .remove(&rule)
            .unwrap_or_default()
            .into_iter()
            .map(|(k, v)| (k, PyJson::Array(v)))
            .collect();
        if let Some(keys) = rule_refs.get(&rule) {
            let linked: Vec<PyJson> = keys.iter().filter_map(|k| trials.get(k).cloned()).collect();
            if !linked.is_empty() {
                obj.push(("trials".into(), PyJson::Array(linked)));
            }
        }
        result.push((rule, PyJson::Object(obj)));
    }
    Ok(result)
}

fn validate_saved_trial(row: &PyJson) -> Option<(String, PyJson)> {
    if !row.is_object() {
        return None;
    }
    let id = row.get("id")?.as_str()?;
    if !TRIAL_ID_RE.is_match(id) {
        return None;
    }
    let func = row.get("function")?.as_str()?;
    let compiler = row.get("compiler")?.as_str()?;
    let flags = row.get("flags")?.as_str()?;
    let exact = row.get("exact")?.as_bool_strict()?;
    let score = match row.get("score") {
        None | Some(PyJson::Null) => PyJson::Null,
        Some(v) => PyJson::Int(v.as_i64_strict()?),
    };
    let cleaned = PyJson::Object(vec![
        ("id".into(), PyJson::Str(id.to_string())),
        ("function".into(), PyJson::Str(func.to_string())),
        ("compiler".into(), PyJson::Str(compiler.to_string())),
        ("flags".into(), PyJson::Str(flags.to_string())),
        ("exact".into(), PyJson::Bool(exact)),
        ("score".into(), score),
    ]);
    Some((id.to_string(), cleaned))
}

fn read_verification(
    store: &Connection,
    pid: i64,
    cache: &mut PayloadCache,
) -> Result<Vec<(String, PyJson)>, String> {
    if !table_exists(store, "verified_matches") {
        return Ok(vec![]);
    }
    let mut stmt = store
        .prepare(
            "SELECT b.function_id, f.name, b.details, b.source, b.header \
             FROM main.verified_matches b JOIN main.functions f ON f.id=b.function_id \
             WHERE f.project_id=?1 ORDER BY b.function_id",
        )
        .map_err(|e| format!("verified_matches query: {e}"))?;
    let mut rows = stmt.query([pid]).map_err(|e| format!("verified_matches exec: {e}"))?;
    let mut matches: Vec<(String, PyJson)> = Vec::new();
    let mut sources: Vec<(String, PyJson)> = Vec::new();
    let mut headers: Vec<(String, PyJson)> = Vec::new();

    while let Some(r) = rows.next().map_err(|e| e.to_string())? {
        let name: String = r.get(1).map_err(|e| e.to_string())?;
        let details_raw = read_text_or_blob(store, r.get_ref(2).map_err(|e| e.to_string())?, cache)?
            .ok_or("verified_matches details null")?;
        let source_text = read_text_or_blob(store, r.get_ref(3).map_err(|e| e.to_string())?, cache)?
            .ok_or("verified_matches source null")?;
        let header_text = read_text_or_blob(store, r.get_ref(4).map_err(|e| e.to_string())?, cache)?
            .ok_or("verified_matches header null")?;
        let details = PyJson::parse(&details_raw)?;
        let src_sha = details
            .get("source_sha256")
            .and_then(PyJson::as_str)
            .ok_or("verified_matches missing source_sha256")?
            .to_string();
        obj_set(&mut sources, src_sha, PyJson::Str(source_text));
        if let Some(hdr_sha) = details.get("header_sha256").and_then(PyJson::as_str) {
            if !hdr_sha.is_empty() {
                obj_set(&mut headers, hdr_sha.to_string(), PyJson::Str(header_text));
            }
        }
        obj_set(&mut matches, name, details);
    }
    if matches.is_empty() {
        return Ok(vec![]);
    }
    Ok(vec![
        ("matches".into(), PyJson::Object(matches)),
        ("sources".into(), PyJson::Object(sources)),
        ("headers".into(), PyJson::Object(headers)),
    ])
}

fn read_recovered(store: &Connection, pid: i64, fn_rows: &[FnMetaRow]) -> Result<Vec<PyJson>, String> {
    let mut names: Vec<String> = Vec::new();
    let mut expected: HashMap<String, (Option<i64>, Option<i64>)> = HashMap::new();
    for r in fn_rows {
        let Some(raw) = r.meta.as_deref() else { continue };
        if !raw.contains("found_after_split")
            && !raw.contains("donor_boundary")
            && !raw.contains("reviewed_recompile")
        {
            continue;
        }
        let Ok(meta) = PyJson::parse(raw) else { continue };
        if !meta.is_object() {
            continue;
        }
        let is_rec = meta.get("found_after_split").and_then(PyJson::as_bool_strict) == Some(true)
            || meta.get("donor_boundary").is_some_and(PyJson::is_object)
            || meta.get("reviewed_recompile").is_some_and(PyJson::is_object);
        if is_rec {
            names.push(r.name.clone());
            expected.insert(r.name.clone(), (r.vram, r.size));
        }
    }
    if names.is_empty() {
        return Ok(vec![]);
    }
    let placeholders = (0..names.len())
        .map(|i| format!("?{}", i + 2))
        .collect::<Vec<_>>()
        .join(",");
    let sql = format!(
        "SELECT name, rom_offset, vram, size, target FROM main.functions \
         WHERE project_id=?1 AND name IN ({placeholders}) ORDER BY rom_offset, name"
    );
    let mut stmt = store.prepare(&sql).map_err(|e| format!("recovered query: {e}"))?;
    let mut params: Vec<&dyn rusqlite::ToSql> = Vec::with_capacity(names.len() + 1);
    params.push(&pid);
    for n in &names {
        params.push(n);
    }
    let mut rows = stmt
        .query(rusqlite::params_from_iter(params))
        .map_err(|e| format!("recovered exec: {e}"))?;
    let mut result = Vec::new();
    while let Some(r) = rows.next().map_err(|e| e.to_string())? {
        let name: String = r.get(0).map_err(|e| e.to_string())?;
        let rom_offset: Option<i64> = r.get(1).map_err(|e| e.to_string())?;
        let vram: Option<i64> = r.get(2).map_err(|e| e.to_string())?;
        let size: Option<i64> = r.get(3).map_err(|e| e.to_string())?;
        let target: Option<Vec<u8>> = r.get(4).map_err(|e| e.to_string())?;
        if expected.get(&name) != Some(&(vram, size)) {
            return Err("project changed while saving recovered functions".into());
        }
        let (Some(rom_offset), Some(vram), Some(size), Some(target)) = (rom_offset, vram, size, target) else {
            return Err(format!("recovered function {name} missing placement or target"));
        };
        if size <= 0 || target.len() != size as usize {
            return Err(format!("recovered function {name} invalid target size"));
        }
        result.push(PyJson::Object(vec![
            ("name".into(), PyJson::Str(name)),
            ("rom_offset".into(), PyJson::Int(rom_offset)),
            ("vram".into(), PyJson::Int(vram)),
            ("size".into(), PyJson::Int(size)),
            ("sha256".into(), PyJson::Str(sha256_hex(&target))),
        ]));
    }
    if result.len() != names.len() {
        return Err("project changed while saving recovered functions".into());
    }
    Ok(result)
}

fn read_latest_headers(
    store: &Connection,
    pid: i64,
    units: &BTreeSet<String>,
    cache: &mut PayloadCache,
) -> Result<HashMap<String, String>, String> {
    let mut latest_hash_by_unit: HashMap<String, Option<String>> = HashMap::new();
    {
        let mut stmt = store
            .prepare(
                "SELECT h.unit, h.header_hash FROM context_history h \
                 JOIN (SELECT unit, MAX(version) AS version FROM context_history \
                       WHERE project_id=?1 GROUP BY unit) m \
                 ON h.project_id=?1 AND h.unit=m.unit AND h.version=m.version",
            )
            .map_err(|e| format!("context_history query: {e}"))?;
        let mut rows = stmt.query([pid]).map_err(|e| format!("context_history exec: {e}"))?;
        while let Some(r) = rows.next().map_err(|e| e.to_string())? {
            let unit: String = r.get(0).map_err(|e| e.to_string())?;
            let hash: Option<String> = r.get(1).map_err(|e| e.to_string())?;
            latest_hash_by_unit.insert(unit, hash);
        }
    }
    let common_hash = latest_hash_by_unit.get("").cloned().flatten();
    let mut out = HashMap::with_capacity(units.len());
    for unit in units {
        let hash_opt = match latest_hash_by_unit.get(unit) {
            Some(h) => h.clone(),
            None => common_hash.clone(),
        };
        let text = match hash_opt {
            None => String::new(),
            Some(hash) => {
                if let Some(cached) = cache.get(&hash) {
                    cached.to_string()
                } else {
                    let payload: Vec<u8> = store
                        .query_row(
                            "SELECT payload FROM header_blobs WHERE hash=?1",
                            [&hash],
                            |r| r.get(0),
                        )
                        .map_err(|e| format!("header_blobs missing {hash}: {e}"))?;
                    cache.unpack_verified(&hash, &payload)?
                }
            }
        };
        out.insert(unit.clone(), text);
    }
    Ok(out)
}

// ---------------------------------------------------------------------------
// CLI entry point (`decomp-mcp-gateway render-saves <db_path>`)
// ---------------------------------------------------------------------------

pub fn serve(args: &[String]) -> i32 {
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!(
            "usage: decomp-mcp-gateway render-saves <db_path>\n\
             persistent newline-delimited JSON worker for incremental progress saves:\n\
             commands: render_partial, shutdown"
        );
        return 0;
    }
    let db_path = match args.first() {
        Some(p) if !p.is_empty() => PathBuf::from(p),
        _ => {
            eprintln!("render-saves: missing <db_path>");
            return 2;
        }
    };
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    let mut cache = PayloadCache::new();

    for line in stdin.lock().lines() {
        let line = match line {
            Ok(l) => l,
            Err(_) => break,
        };
        if line.trim().is_empty() {
            continue;
        }
        let req: RenderRequest = match serde_json::from_str(&line) {
            Ok(r) => r,
            Err(e) => {
                let reply = json!({"id": Value::Null, "ok": false, "fallback": true, "reason": format!("bad request: {e}")});
                if writeln!(out, "{reply}").is_err() || out.flush().is_err() {
                    break;
                }
                continue;
            }
        };
        if req.cmd == "shutdown" {
            break;
        }
        let reply = if req.cmd == "render_partial" {
            match render_partial(&db_path, &req, &mut cache) {
                Ok((files, matched, best)) => json!({
                    "id": req.id,
                    "ok": true,
                    "files": files,
                    "counts": {"matched": matched, "best": best}
                }),
                Err(reason) => json!({
                    "id": req.id,
                    "ok": false,
                    "fallback": true,
                    "reason": reason
                }),
            }
        } else {
            json!({
                "id": req.id,
                "ok": false,
                "fallback": true,
                "reason": format!("unsupported cmd {}", req.cmd)
            })
        };
        if writeln!(out, "{reply}").is_err() || out.flush().is_err() {
            break;
        }
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn py_json_escapes_and_indents_like_python() {
        let obj = PyJson::Object(vec![
            ("b".into(), PyJson::Int(1)),
            ("a".into(), PyJson::Str("caf\u{e9} \u{1f600}\n\t\"\\".into())),
            ("empty_arr".into(), PyJson::Array(vec![])),
            ("empty_obj".into(), PyJson::Object(vec![])),
            ("f".into(), PyJson::Float(1.0)),
            ("neg0".into(), PyJson::Float(-0.0)),
            ("small".into(), PyJson::Float(1e-5)),
        ]);
        let rendered = obj.to_indent1();
        let expected = concat!(
            "{\n",
            " \"b\": 1,\n",
            " \"a\": \"caf\\u00e9 \\ud83d\\ude00\\n\\t\\\"\\\\\",\n",
            " \"empty_arr\": [],\n",
            " \"empty_obj\": {},\n",
            " \"f\": 1.0,\n",
            " \"neg0\": -0.0,\n",
            " \"small\": 1e-05\n",
            "}"
        );
        assert_eq!(rendered, expected);
    }

    #[test]
    fn py_json_roundtrips_key_order() {
        let raw = r#"{"z": 1, "a": {"y": true, "x": [1, 2.5, "ok"]}, "m": null}"#;
        let parsed = PyJson::parse(raw).unwrap();
        assert_eq!(
            parsed.to_indent1(),
            "{\n \"z\": 1,\n \"a\": {\n  \"y\": true,\n  \"x\": [\n   1,\n   2.5,\n   \"ok\"\n  ]\n },\n \"m\": null\n}"
        );
    }

    #[test]
    fn source_file_shortens_long_names_like_python() {
        assert_eq!(source_file("func_80001000"), "func_80001000.c");
        let long = "a".repeat(260);
        let expected = format!("{}_{}.c", "a".repeat(80), sha256_hex(long.as_bytes()));
        assert_eq!(source_file(&long), expected);
    }

    #[test]
    fn auto_name_matches_expected_patterns() {
        assert!(AUTO_NAME.is_match("func_80001000"));
        assert!(AUTO_NAME.is_match("D_80012345_ovl_01"));
        assert!(AUTO_NAME.is_match("sub_8000ABCD_overlay_003"));
        assert!(!AUTO_NAME.is_match("player_update"));
        assert!(!AUTO_NAME.is_match("func_80001000_extra"));
    }
}
