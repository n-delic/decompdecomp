//! The Deep Permuter's "CPU constant ranking" in the Rust search (`--rank-immediates`), as app/deep_candidate_order.py does it in
//! the Python search: each batch the engine proposes is ordered, stably, by how close a 32-bit literal the candidate adds (one its
//! parent did not have) comes to a constant the target builds with an adjacent LUI/ORI pair, in differing bits. The target's
//! constants are read by the app (`arch.split_immediates`, relocations left out) and passed as data; nothing is dropped, only
//! ordered, so a candidate with no new literal keeps its place after the ones that come closer.

use std::collections::HashMap;

use super::deep_permute::{Candidate, SearchEngine, Stats};

/// The distance of a candidate with no new literal: more than any two 32-bit values can differ by.
const FAR: u32 = 33;

/// The 32-bit literals of `source` at or above 0x10000, as `deep_candidate_order._literals` reads them through
/// `decomprepair.repair_tokens.tokens`: comments, strings and character constants are whole tokens (an unterminated one is a
/// single character), identifiers swallow their digits, and a token is a literal when it is all octal, decimal or hexadecimal
/// digits (at most 12 characters with the prefix) and an optional `u`/`l` suffix.
pub fn literals(source: &str) -> Vec<u32> {
    let bytes = source.as_bytes();
    let mut values = Vec::new();
    let mut at = 0;
    while at < bytes.len() {
        let rest = &bytes[at..];
        let byte = rest[0];
        let length = match rest {
            [b'/', b'*', tail @ ..] => tail.windows(2).position(|pair| pair == b"*/").map_or(1, |end| end + 4),
            [b'/', b'/', tail @ ..] => 2 + tail.iter().position(|&b| b == b'\n').unwrap_or(tail.len()),
            [quote @ (b'"' | b'\''), ..] => quoted(rest, *quote).unwrap_or(1),
            _ if byte.is_ascii_alphabetic() || byte == b'_' || byte >= 0x80 => word(rest),
            _ if byte.is_ascii_digit() => {
                let (length, value) = number(rest);
                values.extend(value);
                length
            }
            _ => 1,
        };
        at += length;
    }
    values.sort_unstable();
    values.dedup();
    values
}

/// A quoted token's length, or None when it never closes (then the quote is a token of its own, as the regular expression does).
fn quoted(bytes: &[u8], quote: u8) -> Option<usize> {
    let mut index = 1;
    while index < bytes.len() {
        match bytes[index] {
            byte if byte == quote => return Some(index + 1),
            b'\\' => index += 2,
            _ => index += 1,
        }
    }
    None
}

/// An identifier: `[A-Za-z_]\w*`. A non-ASCII character is a word character to Python's `\w`; its bytes are kept together here.
fn word(bytes: &[u8]) -> usize {
    1 + bytes[1..].iter().take_while(|&&b| b.is_ascii_alphanumeric() || b == b'_' || b >= 0x80).count()
}

/// A number token (`0[xX][0-9a-fA-F]+[uUlL]*` or `\d+[uUlL]*`) and its value when it is a ranked literal.
fn number(bytes: &[u8]) -> (usize, Option<u32>) {
    let hex = matches!(bytes, [b'0', b'x' | b'X', digit, ..] if digit.is_ascii_hexdigit());
    let start = if hex { 2 } else { 0 };
    let mut end = start;
    while bytes.get(end).is_some_and(|b| if hex { b.is_ascii_hexdigit() } else { b.is_ascii_digit() }) {
        end += 1;
    }
    let digits = end;
    while matches!(bytes.get(end), Some(b'u' | b'U' | b'l' | b'L')) {
        end += 1;
    }
    let radix = if hex { 16 } else if bytes[0] == b'0' { 8 } else { 10 };
    let value = (digits <= 12)
        .then(|| std::str::from_utf8(&bytes[start..digits]).ok())
        .flatten()
        .and_then(|text| u64::from_str_radix(text, radix).ok())
        .filter(|value| (0x10000..=0xffff_ffff).contains(value))
        .map(|value| value as u32);
    (end, value)
}

/// How far the closest literal a candidate adds is from a target constant, in differing bits (`FAR` when it adds none).
pub fn distance(candidate: &[u32], parent: &[u32], target: &[u32]) -> u32 {
    candidate.iter()
        .filter(|value| parent.binary_search(value).is_err())
        .flat_map(|value| target.iter().map(move |expected| (value ^ expected).count_ones()))
        .min()
        .unwrap_or(FAR)
}

/// `candidates` in ranked order: stably by `distance`, each against its own parent's literals (`root` for a candidate with none).
pub fn order(candidates: Vec<Candidate>, root: &[u32], known: &HashMap<u64, Vec<u32>>, target: &[u32]) -> (Vec<Candidate>, Vec<Vec<u32>>) {
    let found: Vec<Vec<u32>> = candidates.iter().map(|candidate| literals(&candidate.source)).collect();
    if candidates.len() < 2 || target.is_empty() {
        return (candidates, found);
    }
    let mut keyed: Vec<(u32, Candidate, Vec<u32>)> = candidates.into_iter().zip(found).map(|(candidate, values)| {
        let parent = candidate.parent.and_then(|id| known.get(&id)).map_or(root, Vec::as_slice);
        (distance(&values, parent, target), candidate, values)
    }).collect();
    keyed.sort_by_key(|(distance, _, _)| *distance);
    keyed.into_iter().map(|(_, candidate, values)| (candidate, values)).unzip()
}

/// An engine whose batches come out ranked: the literals of each proposed candidate are kept so its children are ranked against it.
pub struct RankedEngine {
    inner: Box<dyn SearchEngine>,
    target: Vec<u32>,
    root: Vec<u32>,
    known: HashMap<u64, Vec<u32>>,
}

impl RankedEngine {
    pub fn new(inner: Box<dyn SearchEngine>, source: &str, target: &[u32]) -> RankedEngine {
        let mut target = target.to_vec();
        target.sort_unstable();
        target.dedup();
        RankedEngine { inner, target, root: literals(source), known: HashMap::new() }
    }
}

impl SearchEngine for RankedEngine {
    fn next_batch(&mut self, n: usize) -> Vec<Candidate> {
        let batch = self.inner.next_batch(n);
        let (ranked, found) = order(batch, &self.root, &self.known, &self.target);
        for (candidate, values) in ranked.iter().zip(found) {
            if !values.is_empty() {
                self.known.insert(candidate.id, values);
            }
        }
        ranked
    }

    fn report(&mut self, id: u64, score: Option<i64>, matched: bool) {
        self.inner.report(id, score, matched);
    }

    fn report_rows(&mut self, id: u64, score: Option<i64>, matched: bool, rows: Option<Vec<[String; 3]>>) {
        self.inner.report_rows(id, score, matched, rows);
    }

    fn report_output(&mut self, id: u64, score: Option<i64>, matched: bool, rows: Option<Vec<[String; 3]>>, output: Option<String>) {
        self.inner.report_output(id, score, matched, rows, output);
    }

    fn done(&self) -> bool {
        self.inner.done()
    }

    fn best(&self) -> Option<(u64, i64)> {
        self.inner.best()
    }

    fn stats(&self) -> Stats {
        self.inner.stats()
    }

    fn handoff(&self) -> Vec<String> {
        self.inner.handoff()
    }

    fn best_source(&self) -> Option<String> {
        self.inner.best_source()
    }
}

/// `--rank-immediates`: comma-separated constants, hexadecimal with `0x` or decimal.
pub fn parse(text: &str) -> Result<Vec<u32>, String> {
    text.split(',').map(str::trim).filter(|part| !part.is_empty()).map(|part| {
        let parsed = match part.strip_prefix("0x").or_else(|| part.strip_prefix("0X")) {
            Some(hex) => u32::from_str_radix(hex, 16),
            None => part.parse::<u32>(),
        };
        parsed.map_err(|_| format!("--rank-immediates is not a list of 32-bit constants: {part}"))
    }).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn candidate(id: u64, source: &str, parent: Option<u64>) -> Candidate {
        Candidate { id, family: "test".into(), source: source.into(), parent }
    }

    #[test]
    fn literals_are_read_as_the_python_tokens_read_them() {
        assert_eq!(literals("x = 0x12345678; y = 65536u; z = 0200000L; w = 65535;"), vec![0x10000, 0x1234_5678]);
        // comments, strings, character constants and identifiers hide their digits; 09 is no literal; too long a spelling is none
        assert!(literals("/* 0x12345 */ // 70000\n\"70000\" '\\x70000' a70000 _9999999 09999999 0x0000000012345").is_empty());
        // an unterminated comment or string is one character, and what follows is read again
        assert_eq!(literals("/* 70000"), vec![70000]);
        assert_eq!(literals("\" 70000"), vec![70000]);
        assert_eq!(literals("4294967295 4294967296"), vec![0xffff_ffff]);
    }

    #[test]
    fn a_batch_is_ordered_stably_by_the_bits_its_new_literals_miss_the_targets_by() {
        let target = [0x8001_0000u32];
        let root = literals("int f(void) { return 0x80000000; }");
        let batch = vec![
            candidate(1, "int f(void) { return 0x80000000; }", None),       // nothing new
            candidate(2, "int f(void) { return 0x80030000; }", None),       // 2 bits off
            candidate(3, "int f(void) { return 0x80010000; }", None),       // exact
            candidate(4, "int f(void) { return 0x80000000 + 1; }", None),   // nothing new
            candidate(5, "int f(void) { return 0x800f0000; }", None),       // 3 bits off
            candidate(6, "int f(void) { return 0x80020000; }", None),       // 2 bits off, after 2
        ];
        let (ranked, _) = order(batch, &root, &HashMap::new(), &target);
        assert_eq!(ranked.iter().map(|c| c.id).collect::<Vec<_>>(), vec![3, 2, 6, 5, 1, 4]);
    }

    #[test]
    fn a_child_is_ranked_against_its_own_parent_and_nothing_changes_without_targets() {
        let target = [0x0001_2345u32];
        let mut known = HashMap::new();
        known.insert(7, vec![0x12345]);
        // under parent 7 the exact constant is not new, so the child adding a near one comes first
        let batch = vec![candidate(1, "a = 0x12345;", Some(7)), candidate(2, "a = 0x12344;", Some(7))];
        let (ranked, _) = order(batch.clone(), &[], &known, &target);
        assert_eq!(ranked.iter().map(|c| c.id).collect::<Vec<_>>(), vec![2, 1]);
        let (same, _) = order(batch, &[], &known, &[]);
        assert_eq!(same.iter().map(|c| c.id).collect::<Vec<_>>(), vec![1, 2]);
    }

    #[test]
    fn the_immediates_argument_reads_hex_and_decimal() {
        assert_eq!(parse("0x80010000, 65536,").unwrap(), vec![0x8001_0000, 65536]);
        assert!(parse("0x1_0000_0000").is_err());
    }
}
