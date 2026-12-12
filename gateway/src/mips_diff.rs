//! Instruction normalization and diff classification for MIPS candidates.

mod disasm;

use std::collections::{BTreeMap, HashMap, HashSet};
use std::sync::LazyLock;

use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::matching_blocks::{matching_blocks, Block};
use crate::mips_link::bytes;
use crate::rom_judge::{DELETION, INSERTION, REORDER};

pub const VERSION: u64 = 1;

static REGISTER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
    r"^\$?(r[a-z0-9]+|e[a-z]{2}|[a-d][lhx]|[sd]il?|[bs]pl?|[xyz]mm\d+|r\d+[dwb]?|zero|at|v\d+|a[0-3]|t\d|s[0-8]|k[01]|gp|fp|ra|f\d+|[SCRME]\d{3}|cr\d|lr|pc|ip|sb|sl|d\d+|s\d+)$"
).unwrap()
});
static NUMBER: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)^-?(0x[0-9a-f]+|\d+)$").unwrap());
static STACK: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\b(rsp|rbp|esp|ebp|\$?sp|\$?fp)\b").unwrap());
static TOKEN: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[\w.$<>+@-]+|\S").unwrap());
static BRANCH: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^(j|b|loop|[ct]bn?z\b)").unwrap());
static NOT_BRANCH: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"^(bic|bf[ic]|bfm|bfxil|bkpt|brk|bti|(?:bt[crs]?|bsf|bsr|bswap|bound|bextr|break)\b)",
    )
    .unwrap()
});
static TARGET: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?:^|[\s,])(?P<token>#?(?:\.L(?P<label>[0-9a-fA-F]+)|(?P<number>0x[0-9a-fA-F]+|\d+)))$",
    )
    .unwrap()
});
static SELF_TARGET: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^(.+?)(?:([+-])(0x[0-9a-fA-F]+|\d+))?$").unwrap());

const STACK_MOVE: i64 = 1;
const REGISTER_MOVE: i64 = 5;
const OPERAND_CHANGE: i64 = 10;
const MEANING_CHANGE: i64 = 150;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq, PartialOrd, Ord)]
pub(crate) struct Reloc(pub(crate) i64, pub(crate) i64, pub(crate) String, pub(crate) i64);

#[derive(Deserialize)]
struct Function {
    name: String,
    big_endian: bool,
    code: String,
    relocs: Vec<Reloc>,
}

#[derive(Deserialize)]
struct Request {
    target: Function,
    candidate: Function,
    #[serde(flatten)]
    options: Options,
}

#[derive(Deserialize)]
struct Options {
    align_branches: bool,
    #[serde(default)]
    details: bool,
    #[serde(default)]
    summary: bool,
}

pub(crate) struct Insn {
    offset: i64,
    encoding: Vec<u8>,
    mnemonic: String,
    operands: String,
}

impl Insn {
    fn text(&self) -> String {
        if self.operands.is_empty() {
            self.mnemonic.trim().to_owned()
        } else {
            format!("{} {}", self.mnemonic, self.operands)
                .trim()
                .to_owned()
        }
    }
}

fn number(value: &str) -> bool {
    if !value.is_ascii() {
        return NUMBER.is_match(value);
    }
    let s = value.strip_prefix('-').unwrap_or(value);
    if let Some(hex) = s.strip_prefix("0x").or_else(|| s.strip_prefix("0X")) {
        !hex.is_empty() && hex.bytes().all(|b| b.is_ascii_hexdigit())
    } else {
        !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit())
    }
}

fn is_branch(mnemonic: &str) -> bool {
    let Some(&first) = mnemonic.as_bytes().first() else {
        return false;
    };
    if !matches!(first, b'j' | b'b' | b'l' | b'c' | b't') {
        return false;
    }
    BRANCH.is_match(mnemonic) && !NOT_BRANCH.is_match(mnemonic)
}

fn is_stack(operands: &str) -> bool {
    (operands.contains("sp") || operands.contains("fp")) && STACK.is_match(operands)
}

fn is_register(token: &str) -> bool {
    if let Some(rest) = token.strip_prefix('$') {
        let bytes = rest.as_bytes();
        match bytes {
            b"zero" | b"at" | b"gp" | b"sp" | b"fp" | b"ra" => return true,
            [b'v' | b'f' | b's', d] if d.is_ascii_digit() => return true,
            [b'v' | b'f' | b's', d1, d2] if d1.is_ascii_digit() && d2.is_ascii_digit() => return true,
            [b'a', b'0'..=b'3'] | [b't', b'0'..=b'9'] | [b'k', b'0'..=b'1'] => return true,
            _ => {}
        }
    }
    REGISTER.is_match(token)
}

fn is_token_word(byte: u8) -> bool {
    byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'.' | b'$' | b'<' | b'>' | b'+' | b'@' | b'-')
}

fn tokens(operands: &str) -> Vec<&str> {
    if !operands.is_ascii() {
        return TOKEN
            .find_iter(operands)
            .map(|token| token.as_str())
            .collect();
    }
    let bytes = operands.as_bytes();
    let mut out = Vec::with_capacity(8);
    let mut i = 0;
    while i < bytes.len() {
        while i < bytes.len() && bytes[i].is_ascii_whitespace() {
            i += 1;
        }
        if i >= bytes.len() {
            break;
        }
        let start = i;
        if is_token_word(bytes[i]) {
            i += 1;
            while i < bytes.len() && is_token_word(bytes[i]) {
                i += 1;
            }
        } else {
            i += 1;
        }
        out.push(&operands[start..i]);
    }
    out
}

fn values(tokens: &[&str]) -> Vec<String> {
    let mut result = Vec::new();
    for token in tokens {
        if !token.starts_with(".L")
            && token
                .as_bytes()
                .first()
                .is_some_and(|byte| byte.is_ascii_alphanumeric() || b"_<$-".contains(byte))
        {
            let low = token.to_ascii_lowercase();
            if !is_register(&low) {
                result.push(low);
            }
        }
    }
    result.sort_unstable();
    result
}

type Meaning = (String, Vec<String>);

fn meaning(insn: &Insn) -> Meaning {
    (
        insn.mnemonic.to_ascii_lowercase(),
        values(&tokens(&insn.operands)),
    )
}

fn changes_meaning(mnemonic: &str, left: &str, right: &str, a: &[&str], b: &[&str]) -> bool {
    let (mut va, mut vb) = (values(a), values(b));
    if is_branch(&mnemonic.to_ascii_lowercase()) {
        va.retain(|value| !number(value.trim_start_matches('#')));
        vb.retain(|value| !number(value.trim_start_matches('#')));
    }
    if va == vb {
        return false;
    }
    if is_stack(left) && is_stack(right) {
        va.retain(|value| !number(value));
        vb.retain(|value| !number(value));
        return va != vb;
    }
    true
}

fn classify(mnemonic: &str, left: &str, right: &str) -> i64 {
    if left.trim_end() == right.trim_end() {
        return 0;
    }
    let (a, b) = (tokens(left), tokens(right));
    if a.len() == b.len() {
        let changed = || a.iter().zip(&b).filter(|(x, y)| x != y);
        if changed().all(|(x, y)| is_register(x) && is_register(y)) {
            return REGISTER_MOVE;
        }
        if is_stack(left) && changed().all(|(x, y)| number(x) && number(y)) {
            return STACK_MOVE;
        }
    }
    if changes_meaning(mnemonic, left, right, &a, &b) {
        MEANING_CHANGE
    } else {
        OPERAND_CHANGE
    }
}

fn integer(value: &str) -> Option<i64> {
    if let Some(hex) = value.strip_prefix("0x") {
        i64::from_str_radix(hex, 16).ok()
    } else {
        value.parse().ok()
    }
}

fn branch_target(insn: &Insn, own: &str) -> Option<(i64, usize)> {
    if !is_branch(&insn.mnemonic.to_ascii_lowercase()) {
        return None;
    }
    let operands = insn.operands.trim();
    if let Some(target) = TARGET.captures(operands) {
        let offset = if let Some(label) = target.name("label") {
            i64::from_str_radix(label.as_str(), 16).ok()?
        } else {
            integer(target.name("number")?.as_str())?
        };
        return Some((offset, target.name("token")?.start()));
    }
    if own.is_empty() {
        return None;
    }
    let last = operands.rsplit([' ', '\t', '\r', '\n', ',']).next()?;
    let symbol = SELF_TARGET.captures(last.trim_matches(['<', '>']))?;
    if symbol.get(1)?.as_str() != own {
        return None;
    }
    let offset = symbol
        .get(3)
        .map_or(Some(0), |value| integer(value.as_str()))?;
    let negative = symbol.get(2).is_some_and(|sign| sign.as_str() == "-");
    Some((
        if negative { -offset } else { offset },
        operands.len() - last.len(),
    ))
}

fn insn_offsets(insns: &[Insn]) -> HashMap<i64, usize> {
    let mut offsets: HashMap<_, _> = insns
        .iter()
        .enumerate()
        .map(|(i, insn)| (insn.offset, i))
        .collect();
    if let Some(last) = insns.last() {
        offsets.insert(
            last.offset + (last.encoding.len() as i64).max(1),
            insns.len(),
        );
    }
    offsets
}

struct Flow<'a> {
    left: &'a HashMap<i64, usize>,
    right: HashMap<i64, usize>,
    pair: Vec<Option<usize>>,
    names: (&'a str, &'a str),
}

impl<'a> Flow<'a> {
    fn new(left_offsets: &'a HashMap<i64, usize>, left_len: usize, right: &[Insn], blocks: &[Block], names: (&'a str, &'a str)) -> Self {
        let mut pair = vec![None; left_len + 1];
        let (mut a, mut b) = (0, 0);
        for block in blocks {
            // Python pairs both equal and replace ranges, but an insert/delete has nothing to pair.
            for (i, j) in (a..block.a)
                .zip(b..block.b)
                .chain((block.a..block.a + block.size).zip(block.b..block.b + block.size))
            {
                pair[i] = Some(j);
            }
            a = block.a + block.size;
            b = block.b + block.size;
        }
        pair[left_len] = Some(right.len());
        Self {
            left: left_offsets,
            right: insn_offsets(right),
            pair,
            names,
        }
    }

    fn operands(&self, a: &Insn, b: &Insn) -> Option<(String, String)> {
        let (target, a_start) = branch_target(a, self.names.0)?;
        let (candidate, b_start) = branch_target(b, self.names.1)?;
        if self.pair[*self.left.get(&target)?] != Some(*self.right.get(&candidate)?) {
            return None;
        }
        Some((
            format!("{}.Lbranch", &a.operands[..a_start]),
            format!("{}.Lbranch", &b.operands[..b_start]),
        ))
    }
}

fn align_prepared(left_mnemonics: &[u32], base_ids: &HashMap<String, u32>, right: &[Insn]) -> Vec<Block> {
    let mut next_id = base_ids.len() as u32;
    let mut extra_ids: HashMap<&str, u32> = HashMap::new();
    let b: Vec<u32> = right
        .iter()
        .map(|insn| {
            if let Some(&id) = base_ids.get(insn.mnemonic.as_str()) {
                id
            } else {
                *extra_ids.entry(insn.mnemonic.as_str()).or_insert_with(|| {
                    let id = next_id;
                    next_id += 1;
                    id
                })
            }
        })
        .collect();
    matching_blocks(left_mnemonics, &b, next_id as usize)
}

struct CompareOutput {
    score: u64,
    max_score: u64,
    rows: Vec<[String; 3]>,
    bytes_match: bool,
    penalty: i64,
    missing: BTreeMap<String, u64>,
    extra: BTreeMap<String, u64>,
}

fn compare_prepared(
    target: &PreparedComparison,
    right: &[Insn],
    right_name: &str,
    options: &Options,
    bytes_match: bool,
) -> CompareOutput {
    let left = &target.instructions;
    let blocks = align_prepared(&target.left_mnemonics, &target.mnemonic_ids, right);
    let flow = options
        .align_branches
        .then(|| Flow::new(&target.left_offsets, left.len(), right, &blocks, (&target.function.name, right_name)));
    // Lazily compute right_meanings and unmatched balance only if a MEANING_CHANGE actually occurs.
    let mut meaning_state: Option<(Vec<Meaning>, HashMap<&Meaning, i64>, HashMap<Meaning, i64>)> = None;
    let (mut missing, mut extra) = (BTreeMap::new(), BTreeMap::new());
    let mut rows: Vec<[String; 3]> = if options.details {
        Vec::with_capacity(left.len().max(right.len()))
    } else {
        Vec::new()
    };
    let (mut a, mut b, mut penalty) = (0, 0, 0);
    for block in blocks {
        for i in a..block.a {
            *missing.entry(target.left_texts[i].clone()).or_insert(0) += 1;
        }
        for insn in &right[b..block.b] {
            *extra.entry(insn.text()).or_insert(0) += 1;
        }
        if options.details {
            for k in 0..(block.a - a).max(block.b - b) {
                let l = (a + k < block.a).then(|| target.left_texts[a + k].clone());
                let r = right[b..block.b].get(k).map(Insn::text);
                let mark = match (&l, &r) {
                    (Some(_), Some(_)) => "|",
                    (Some(_), None) => "<",
                    _ => ">",
                };
                rows.push([
                    mark.to_owned(),
                    l.unwrap_or_default(),
                    r.unwrap_or_default(),
                ]);
            }
        }
        for k in 0..block.size {
            let (i, j) = (block.a + k, block.b + k);
            let (l, r) = (&left[i], &right[j]);
            let normalized = if l.operands != r.operands {
                flow.as_ref().and_then(|flow| flow.operands(l, r))
            } else {
                None
            };
            let (lop, rop) = normalized
                .as_ref()
                .map_or((l.operands.as_str(), r.operands.as_str()), |(l, r)| {
                    (l.as_str(), r.as_str())
                });
            let mut cost = classify(&l.mnemonic, lop, rop);
            if cost == MEANING_CHANGE {
                let (right_meanings, left_unmatched, right_unmatched) = meaning_state.get_or_insert_with(|| {
                    let right_meanings: Vec<_> = right.iter().map(meaning).collect();
                    let mut balance: HashMap<&Meaning, i64> = target.left_balance.iter().map(|(k, &v)| (k, v)).collect();
                    let mut right_only: HashMap<Meaning, i64> = HashMap::new();
                    for key in &right_meanings {
                        if let Some(entry) = balance.get_mut(key) {
                            *entry -= 1;
                        } else {
                            *right_only.entry(key.clone()).or_insert(0) += 1;
                        }
                    }
                    let mut left_unmatched: HashMap<&Meaning, i64> = HashMap::new();
                    let mut right_unmatched: HashMap<Meaning, i64> = right_only;
                    for (key, count) in balance {
                        if count > 0 {
                            left_unmatched.insert(key, count);
                        } else if count < 0 {
                            *right_unmatched.entry(key.clone()).or_insert(0) += -count;
                        }
                    }
                    (right_meanings, left_unmatched, right_unmatched)
                });
                let lt = left_unmatched.entry(&target.left_meanings[i]).or_insert(0);
                let rt = right_unmatched.entry(right_meanings[j].clone()).or_insert(0);
                if *lt > 0 || *rt > 0 {
                    *lt -= 1;
                    *rt -= 1;
                } else {
                    cost = OPERAND_CHANGE;
                }
            }
            penalty += cost;
            if options.details {
                let lt = &target.left_texts[i];
                let rt = if cost == 0 && l.mnemonic == r.mnemonic && l.operands == r.operands {
                    lt.clone()
                } else {
                    r.text()
                };
                let mark = match cost {
                    0 => " ",
                    STACK_MOVE => "s",
                    REGISTER_MOVE => "r",
                    _ => "i",
                };
                if !bytes_match && lt == &rt && l.encoding != r.encoding {
                    let hex = crate::mips_rom::hex;
                    rows.push([
                        "|".to_owned(),
                        format!("{lt} [bytes {}]", hex(&l.encoding)),
                        format!("{rt} [bytes {}]", hex(&r.encoding)),
                    ]);
                } else {
                    rows.push([mark.to_owned(), lt.clone(), rt]);
                }
            }
        }
        a = block.a + block.size;
        b = block.b + block.size;
    }
    let mut reordered = 0;
    if options.details || options.summary {
        for (text, count) in &missing {
            reordered += (*count).min(extra.get(text).copied().unwrap_or(0));
        }
        if reordered != 0 {
            let moved = |text: &str| {
                !text.is_empty() && missing.contains_key(text) && extra.contains_key(text)
            };
            for row in &mut rows {
                if matches!(row[0].as_str(), "|" | "<" | ">") && (moved(&row[1]) || moved(&row[2])) {
                    row[0].clear();
                    row[0].push('o');
                }
            }
        }
    }
    let deletions = missing.values().sum::<u64>() - reordered;
    let insertions = extra.values().sum::<u64>() - reordered;
    let score = if bytes_match {
        0
    } else {
        (penalty as u64 + reordered * REORDER + deletions * DELETION + insertions * INSERTION)
            .max(1)
    };
    CompareOutput {
        score,
        max_score: left.len().max(1) as u64 * INSERTION,
        rows,
        bytes_match,
        penalty,
        missing,
        extra,
    }
}

/// `D_` and eight hex digits: the split's name for a fixed address (`rom.match.equivalent_literal_relocs`).
fn is_literal_symbol(symbol: &str) -> bool {
    symbol.len() == 10 && symbol.starts_with("D_") && symbol[2..].bytes().all(|byte| byte.is_ascii_hexdigit())
}

/// A LUI/ADDU/LH or LW macro expansion with one unscaled register index.
fn indexed_literal_load_address(sequence: &[u8], big_endian: bool) -> Option<u32> {
    let word = |at| {
        let bytes: [u8; 4] = sequence[at..at + 4].try_into().unwrap();
        if big_endian { u32::from_be_bytes(bytes) } else { u32::from_le_bytes(bytes) }
    };
    let (high, add, low) = (word(0), word(4), word(8));
    let register = (high >> 16) & 31;
    let (left, right) = ((add >> 21) & 31, (add >> 16) & 31);
    if high >> 26 != 15
        || register == 0
        || add & 0xfc0007ff != 0x21
        || (add >> 11) & 31 != register
        || (left != register && right != register)
        || left == right
        || left == 0
        || right == 0
        || !matches!(low >> 26, 33 | 35)
        || (low >> 21) & 31 != register
    {
        return None;
    }
    Some((high << 16).wrapping_add(low as i16 as u32))
}

const MAX_CODE: usize = 8192 * 4;

pub struct PreparedComparison {
    function: Function,
    /// The target's words before masking: what `equivalent_literals` compares a candidate's words with.
    raw: Vec<u8>,
    code: Vec<u8>,
    instructions: Vec<Insn>,
    left_texts: Vec<String>,
    left_meanings: Vec<Meaning>,
    left_balance: HashMap<Meaning, i64>,
    mnemonic_ids: HashMap<String, u32>,
    left_mnemonics: Vec<u32>,
    left_offsets: HashMap<i64, usize>,
    has_literal_relocs: bool,
}

impl PreparedComparison {
    fn new(mut function: Function) -> Result<Option<Self>, String> {
        let mut code = bytes(&json!(function.code))?;
        if code.len() > MAX_CODE
            || !function.name.is_ascii()
            || function.relocs.iter().any(|reloc| !reloc.2.is_ascii())
        {
            return Ok(None);
        }
        let raw = code.clone();
        disasm::mask(&mut code, &function.relocs, function.big_endian);
        let instructions = disasm::decode(&function, &code)?;
        function.relocs.sort_unstable();
        let left_texts: Vec<String> = instructions.iter().map(Insn::text).collect();
        let left_meanings: Vec<Meaning> = instructions.iter().map(meaning).collect();
        let mut left_balance: HashMap<Meaning, i64> = HashMap::new();
        for key in &left_meanings {
            *left_balance.entry(key.clone()).or_insert(0) += 1;
        }
        let mut mnemonic_ids: HashMap<String, u32> = HashMap::new();
        let left_mnemonics: Vec<u32> = instructions
            .iter()
            .map(|insn| {
                let next = mnemonic_ids.len() as u32;
                *mnemonic_ids.entry(insn.mnemonic.clone()).or_insert(next)
            })
            .collect();
        let left_offsets = insn_offsets(&instructions);
        let has_literal_relocs = function.relocs.iter().any(|Reloc(offset, kind, symbol, addend)| {
            matches!(kind, 5 | 6) && is_literal_symbol(symbol) && *addend == 0 && *offset >= 0 && *offset % 4 == 0
        });
        Ok(Some(Self {
            function,
            raw,
            code,
            instructions,
            left_texts,
            left_meanings,
            left_balance,
            mnemonic_ids,
            left_mnemonics,
            left_offsets,
            has_literal_relocs,
        }))
    }

    pub fn from_value(value: &Value) -> Result<Option<Self>, String> {
        Self::new(serde_json::from_value(value.clone()).map_err(|error| error.to_string())?)
    }

    /// Match the ROM linker's annotations. A lone word still needs a clean link
    /// and an unchanged offset. A complete relocation-free indexed load proves
    /// its own address even when another part of the candidate failed to link.
    fn equivalent_literals_bytes(&self, code: &[u8], relocs: &mut Vec<Reloc>, clean: bool) {
        if !self.has_literal_relocs || code.len() % 4 != 0 || self.raw.len() % 4 != 0 {
            return;
        }
        let occupied: HashSet<i64> = relocs.iter().map(|reloc| reloc.0 / 4).collect();
        let symbols: HashSet<&str> = relocs.iter().map(|reloc| reloc.2.as_str()).collect();
        let target_offsets: HashSet<i64> = self.function.relocs.iter().map(|reloc| reloc.0).collect();
        let fixed: HashMap<i64, &Reloc> = self.function.relocs.iter().filter_map(|reloc| {
            let Reloc(off, kind, symbol, addend) = reloc;
            (matches!(kind, 5 | 6) && is_literal_symbol(symbol) && *addend == 0
                && !symbols.contains(symbol.as_str()) && *off >= 0 && *off % 4 == 0
                && (*off as usize) < self.raw.len())
                .then_some((*off, reloc))
        }).collect();
        let mut added = BTreeMap::new();
        let mut indexed = HashMap::new();
        for (&off, &reloc) in &fixed {
            let at = off as usize;
            if clean && code.len() == self.raw.len() && !occupied.contains(&(off / 4))
                && self.raw[at..at + 4] == code[at..at + 4]
            {
                added.insert(off, reloc.clone());
            }
            let Reloc(_, kind, symbol, _) = reloc;
            if *kind != 5 || target_offsets.contains(&(off + 4)) {
                continue;
            }
            let Some(Reloc(_, 6, low_symbol, _)) = fixed.get(&(off + 8)).copied() else {
                continue;
            };
            if low_symbol != symbol {
                continue;
            }
            let sequence = &self.raw[at..at + 12];
            if indexed_literal_load_address(sequence, self.function.big_endian)
                .is_some_and(|address| u32::from_str_radix(&symbol[2..], 16) == Ok(address))
            {
                indexed.insert(sequence, symbol);
            }
        }
        if !indexed.is_empty() {
            for at in (0..code.len().saturating_sub(11)).step_by(4) {
                let off = at as i64;
                if let Some(symbol) = indexed.get(&code[at..at + 12]) {
                    if (off / 4..off / 4 + 3).all(|word| !occupied.contains(&word)) {
                        added.insert(off, Reloc(off, 5, (*symbol).clone(), 0));
                        added.insert(off + 8, Reloc(off + 8, 6, (*symbol).clone(), 0));
                    }
                }
            }
        }
        relocs.extend(added.into_values());
    }

    fn compare_parts(
        &self,
        mut code: Vec<u8>,
        mut relocs: Vec<Reloc>,
        right_name: &str,
        options: &Options,
        clean: bool,
    ) -> Result<Option<CompareOutput>, String> {
        if code.len() > MAX_CODE
            || !right_name.is_ascii()
            || relocs.iter().any(|reloc| !reloc.2.is_ascii())
        {
            return Ok(None);
        }
        self.equivalent_literals_bytes(&code, &mut relocs, clean);
        disasm::mask(&mut code, &relocs, self.function.big_endian);
        relocs.sort_unstable();
        let bytes_match = self.code == code && self.function.relocs == relocs;
        if bytes_match && !options.details && options.summary {
            return Ok(Some(CompareOutput {
                score: 0,
                max_score: self.instructions.len().max(1) as u64 * INSERTION,
                rows: Vec::new(),
                bytes_match: true,
                penalty: 0,
                missing: BTreeMap::new(),
                extra: BTreeMap::new(),
            }));
        }
        let instructions = disasm::decode_parts(self.function.big_endian, &relocs, &code)?;
        Ok(Some(compare_prepared(self, &instructions, right_name, options, bytes_match)))
    }

    fn compare_to_value(&self, out: CompareOutput, options: &Options) -> Value {
        if options.details || options.summary {
            json!({"score": out.score, "max_score": out.max_score, "rows": out.rows, "bytes_match": out.bytes_match})
        } else {
            json!({"operand_penalty": out.penalty, "missing": out.missing, "extra": out.extra, "bytes_match": out.bytes_match})
        }
    }

    pub fn summary(
        &self,
        code: &Value,
        relocs: &Value,
        align_branches: bool,
        clean: bool,
    ) -> Result<Value, String> {
        let code = bytes(code)?;
        let relocs: Vec<Reloc> = serde_json::from_value(relocs.clone()).map_err(|e| e.to_string())?;
        let options = Options { align_branches, details: false, summary: true };
        let Some(out) = self.compare_parts(code, relocs, &self.function.name, &options, clean)? else {
            return Ok(Value::Null);
        };
        Ok(self.compare_to_value(out, &options))
    }

    /// `summary` with the detailed rows (`[marker, target, candidate]` per instruction: the judge's difference rows), for what ranks a
    /// search by the difference (`rows` of the result, `score` as in `summary`).
    pub fn detailed(&self, code: &Value, relocs: &Value, align_branches: bool, clean: bool) -> Result<Value, String> {
        let code = bytes(code)?;
        let relocs: Vec<Reloc> = serde_json::from_value(relocs.clone()).map_err(|e| e.to_string())?;
        let options = Options { align_branches, details: true, summary: true };
        let Some(out) = self.compare_parts(code, relocs, &self.function.name, &options, clean)? else {
            return Ok(Value::Null);
        };
        Ok(self.compare_to_value(out, &options))
    }

    /// Typed fast path for `deep_judge.rs`: avoids hex encoding/decoding and JSON serialization of relocs and rows.
    pub(crate) fn detailed_bytes(
        &self,
        code: &[u8],
        relocs: Vec<Reloc>,
        align_branches: bool,
        clean: bool,
    ) -> Result<Option<(i64, Vec<[String; 3]>)>, String> {
        let options = Options { align_branches, details: true, summary: true };
        let Some(out) = self.compare_parts(code.to_vec(), relocs, &self.function.name, &options, clean)? else {
            return Ok(None);
        };
        Ok(Some((out.score as i64, out.rows)))
    }

    /// Score-only typed fast path for `deep_judge.rs`: computes the exact same score as `detailed_bytes` without
    /// formatting or allocating `Vec<[String; 3]>` diff rows (and short-circuits exact byte matches before disassembly).
    pub(crate) fn score_bytes(
        &self,
        code: &[u8],
        relocs: Vec<Reloc>,
        align_branches: bool,
        clean: bool,
    ) -> Result<Option<i64>, String> {
        let options = Options { align_branches, details: false, summary: true };
        let Some(out) = self.compare_parts(code.to_vec(), relocs, &self.function.name, &options, clean)? else {
            return Ok(None);
        };
        Ok(Some(out.score as i64))
    }
}

pub fn evidence(value: &Value) -> Result<Value, String> {
    let request: Request =
        serde_json::from_value(value.clone()).map_err(|error| error.to_string())?;
    let Some(target) = PreparedComparison::new(request.target)? else {
        return Ok(Value::Null);
    };
    let candidate = request.candidate;
    let code = bytes(&json!(candidate.code))?;
    if code.len() > MAX_CODE
        || !candidate.name.is_ascii()
        || candidate.relocs.iter().any(|reloc| !reloc.2.is_ascii())
    {
        return Ok(Value::Null);
    }
    let mut code = code;
    let mut relocs = candidate.relocs;
    disasm::mask(&mut code, &relocs, candidate.big_endian);
    let instructions = disasm::decode_parts(candidate.big_endian, &relocs, &code)?;
    relocs.sort_unstable();
    let bytes_match = target.code == code && target.function.relocs == relocs;
    let out = compare_prepared(&target, &instructions, &candidate.name, &request.options, bytes_match);
    Ok(target.compare_to_value(out, &request.options))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn functions(left: &[u32], right: &[u32], big_endian: bool) -> Value {
        let function = |words: &[u32]| {
            let code: Vec<_> = words
                .iter()
                .flat_map(|word| {
                    if big_endian {
                        word.to_be_bytes()
                    } else {
                        word.to_le_bytes()
                    }
                })
                .collect();
            json!({"name": "f", "code": crate::mips_rom::hex(&code), "big_endian": big_endian, "relocs": []})
        };
        json!({"target": function(left), "candidate": function(right), "align_branches": true})
    }

    #[test]
    fn annotates_shifted_absolute_indexed_loads_only_with_matching_linked_words() {
        for endian in [true, false] {
            let load = [0x3c01_8011, 0x0081_0821, 0x8422_85bc];
            let words = |parts: &[u32]| {
                parts.iter().flat_map(|word| {
                    if endian { word.to_be_bytes() } else { word.to_le_bytes() }
                }).collect::<Vec<u8>>()
            };
            let mut request = functions(&load, &load, endian);
            request["target"]["relocs"] = json!([
                [0, 5, "D_801085BC", 0], [8, 6, "D_801085BC", 0]
            ]);
            let prepared = PreparedComparison::from_value(&request["target"]).unwrap().unwrap();
            let shifted = [0x2407_0001, load[0], load[1], load[2]];
            let mut relocs = vec![];
            prepared.equivalent_literals_bytes(&words(&shifted), &mut relocs, false);
            assert_eq!(relocs, [
                Reloc(4, 5, "D_801085BC".into(), 0),
                Reloc(12, 6, "D_801085BC".into(), 0)
            ]);

            let changed = [shifted[0], load[0], load[1], 0x8422_85be];
            relocs.clear();
            prepared.equivalent_literals_bytes(&words(&changed), &mut relocs, false);
            assert!(relocs.is_empty());

            let real = Reloc(8, 6, "external".into(), 0);
            relocs.push(real.clone());
            prepared.equivalent_literals_bytes(&words(&shifted), &mut relocs, false);
            assert_eq!(relocs, [real]);
        }
    }

    #[test]
    fn separates_stack_slots_registers_and_changed_data_in_both_byte_orders() {
        for endian in [true, false] {
            let target = [0x8fa2_0004, 0x0085_1021, 0xac82_0004];
            let candidate = [0x8fa2_0008, 0x0086_1821, 0xac82_0008];
            let value = evidence(&functions(&target, &candidate, endian)).unwrap();
            assert_eq!(
                value,
                json!({"operand_penalty": 1 + 5 + 150, "missing": {}, "extra": {}, "bytes_match": false})
            );
        }
    }

    #[test]
    fn detailed_rows_show_reorders_and_hidden_encodings() {
        let mut request = functions(
            &[0x0080_1021, 0xac82_0004],
            &[0xac82_0004, 0x0080_102d],
            true,
        );
        request["details"] = json!(true);
        let result = evidence(&request).unwrap();
        assert_eq!(result["score"], 60);
        assert_eq!(result["max_score"], 200);
        assert_eq!(result["bytes_match"], false);
        assert_eq!(
            result["rows"],
            json!([
                ["o", "", "sw $v0, 4($a0)"],
                [
                    "|",
                    "move $v0, $a0 [bytes 00801021]",
                    "move $v0, $a0 [bytes 0080102d]"
                ],
                ["o", "sw $v0, 4($a0)", ""]
            ])
        );
    }

    #[test]
    fn distinguishes_a_reordered_store_from_a_new_field_offset() {
        let target = [0xac82_0004, 0xac82_0008];
        let reordered = [0xac82_0008, 0xac82_0004];
        let changed = [0xac82_0004, 0xac82_000c];
        assert_eq!(
            evidence(&functions(&target, &reordered, true)).unwrap()["operand_penalty"],
            20
        );
        assert_eq!(
            evidence(&functions(&target, &changed, true)).unwrap()["operand_penalty"],
            150
        );
    }

    #[test]
    fn keeps_a_relocated_self_jump_aligned_with_its_shifted_destination() {
        let a = [0x0800_0002, 0, 0x03e0_0008, 0];
        let b = [0x0800_0003, 0, 0x2402_0001, 0x03e0_0008, 0];
        let mut request = functions(&a, &b, true);
        request["target"]["relocs"] = json!([[0, 4, "f", 2]]);
        request["candidate"]["relocs"] = json!([[0, 4, "f", 3]]);
        let value = evidence(&request).unwrap();
        assert_eq!(value["operand_penalty"], 0);
        assert_eq!(value["extra"].as_object().unwrap().len(), 1);
        request["align_branches"] = json!(false);
        assert_eq!(evidence(&request).unwrap()["operand_penalty"], 150);
    }

    #[test]
    fn a_fixed_address_written_as_a_constant_scores_like_its_d_symbol() {
        // lui $v1, 0xa000; lw $v0, 0($v1): the split names it D_A0000000, the C writes 0xA0000000 (#: Rust deep judge +300).
        let words = [0x3c03_a000u32, 0x8c62_0000];
        let request = functions(&words, &words, true);
        let mut target = request["target"].clone();
        target["relocs"] = json!([[0, 5, "D_A0000000", 0], [4, 6, "D_A0000000", 0]]);
        let prepared = PreparedComparison::from_value(&target).unwrap().unwrap();
        let code = request["candidate"]["code"].clone();
        let shown = prepared.summary(&code, &json!([]), true, true).unwrap();
        assert_eq!(shown["bytes_match"], true);
        assert_eq!(shown["score"], 0);
        assert_eq!(prepared.detailed(&code, &json!([]), true, true).unwrap()["score"], 0);
        // A link with problems (an unknown symbol, data that differs) keeps its plain words, as the app's judge does: +300.
        assert_eq!(prepared.summary(&code, &json!([]), true, false).unwrap()["score"], 300);
        assert_eq!(prepared.detailed(&code, &json!([]), true, false).unwrap()["score"], 300);
        // A different word, a symbol that is not a fixed address, or a candidate relocation of its own still differ.
        let other = functions(&words, &[0x3c03_a001, 0x8c62_0004], true);
        assert_eq!(prepared.summary(&other["candidate"]["code"], &json!([]), true, true).unwrap()["score"], 300);
        target["relocs"] = json!([[0, 5, "gData", 0], [4, 6, "gData", 0]]);
        let named = PreparedComparison::from_value(&target).unwrap().unwrap();
        assert_eq!(named.summary(&code, &json!([]), true, true).unwrap()["bytes_match"], false);
        let own = json!([[0, 5, "other", 0], [4, 6, "other", 0]]);
        assert_eq!(prepared.summary(&code, &own, true, true).unwrap()["bytes_match"], false);
    }

    #[test]
    fn hides_linked_addresses_and_preserves_canonical_addends() {
        let mut request = functions(
            &[0x3c02_8000, 0x8c42_1234],
            &[0x3c02_8100, 0x8c42_5678],
            true,
        );
        let relocs = json!([[0, 5, "data", 0], [4, 6, "data", 4]]);
        request["target"]["relocs"] = relocs.clone();
        request["candidate"]["relocs"] = relocs;
        assert_eq!(evidence(&request).unwrap()["bytes_match"], true);
        request["candidate"]["relocs"][1][3] = json!(8);
        let value = evidence(&request).unwrap();
        assert_eq!(value["bytes_match"], false);
        assert_eq!(value["operand_penalty"], 300);
    }

    #[test]
    #[ignore]
    fn bench_detailed_diff_and_records() {
        use std::time::Instant;
        // Realistic 250-instruction MIPS function with stack loads/stores, register ops, branches, and relocations.
        let pattern: [u32; 10] = [
            0x27bd_ffe0, // addiu $sp, $sp, -32
            0xafbf_001c, // sw $ra, 0x1c($sp)
            0x3c02_8000, // lui $v0, 0x8000
            0x8c42_1234, // lw $v0, 0x1234($v0)
            0x0085_1021, // addu $v0, $a0, $a1
            0x1440_0003, // bne $v0, $zero, +3
            0x2403_0001, // addiu $v1, $zero, 1
            0xac82_0004, // sw $v0, 4($a0)
            0x8fbf_001c, // lw $ra, 0x1c($sp)
            0x03e0_0008, // jr $ra
        ];
        let mut target_words = Vec::with_capacity(250);
        let mut cand_words = Vec::with_capacity(250);
        let mut relocs = Vec::new();
        for block in 0..25 {
            for (k, &w) in pattern.iter().enumerate() {
                target_words.push(w);
                let cw = match (block, k) {
                    (b, 4) if b % 3 == 0 => 0x0086_1821, // reg move
                    (b, 7) if b % 5 == 0 => 0xac82_0008, // meaning change
                    (b, 1) if b % 4 == 0 => 0xafbf_0018, // stack move
                    _ => w,
                };
                cand_words.push(cw);
            }
            let base_off = (block * 10) as i64 * 4;
            relocs.push(json!([base_off + 8, 5, format!("D_8000{:04X}", block * 16), 0]));
            relocs.push(json!([base_off + 12, 6, format!("D_8000{:04X}", block * 16), 0]));
        }
        let mut req = functions(&target_words, &cand_words, true);
        req["target"]["relocs"] = Value::Array(relocs.clone());
        let prepared = PreparedComparison::from_value(&req["target"]).unwrap().unwrap();
        let cand_code = req["candidate"]["code"].clone();
        let cand_relocs = Value::Array(relocs);

        let iters = 500;
        let t0 = Instant::now();
        let mut last_score = 0;
        for _ in 0..iters {
            let res = prepared.detailed(&cand_code, &cand_relocs, true, true).unwrap();
            last_score = res["score"].as_i64().unwrap();
        }
        let diff_ms = t0.elapsed().as_secs_f64() * 1000.0;
        eprintln!(
            "BENCH mips_diff::detailed (250 insns, {iters} iters): total={diff_ms:.2}ms ({:.3}ms/iter, score={last_score})",
            diff_ms / iters as f64
        );

        let raw_bytes = bytes(&cand_code).unwrap();
        let raw_relocs: Vec<Reloc> = serde_json::from_value(cand_relocs).unwrap();
        let t0b = Instant::now();
        let mut last_typed_score = 0;
        for _ in 0..iters {
            let (s, _rows) = prepared.detailed_bytes(&raw_bytes, raw_relocs.clone(), true, true).unwrap().unwrap();
            last_typed_score = s;
        }
        let typed_ms = t0b.elapsed().as_secs_f64() * 1000.0;
        eprintln!(
            "BENCH mips_diff::detailed_bytes (250 insns, {iters} iters): total={typed_ms:.2}ms ({:.3}ms/iter, score={last_typed_score})",
            typed_ms / iters as f64
        );
        assert_eq!(last_score, last_typed_score);

        let t0c = Instant::now();
        let mut last_score_only = 0;
        for _ in 0..iters {
            last_score_only = prepared.score_bytes(&raw_bytes, raw_relocs.clone(), true, true).unwrap().unwrap();
        }
        let score_only_ms = t0c.elapsed().as_secs_f64() * 1000.0;
        eprintln!(
            "BENCH mips_diff::score_bytes (250 insns, {iters} iters): total={score_only_ms:.2}ms ({:.3}ms/iter, score={last_score_only}, speedup={:.2}x)",
            score_only_ms / iters as f64,
            typed_ms / score_only_ms.max(0.001)
        );
        assert_eq!(last_typed_score, last_score_only);

        // Benchmark deep_records::write on 256 items of 200-line C source
        let base_lines: Vec<String> = (0..200).map(|i| format!("    v{i} = a{i} + {i};\n")).collect();
        let base_src = base_lines.join("");
        let base_hash: String = {
            use sha2::{Digest, Sha256};
            Sha256::digest(base_src.as_bytes()).iter().map(|b| format!("{b:02x}")).collect()
        };
        let mut bases = serde_json::Map::new();
        bases.insert(base_hash.clone(), Value::String(base_src.clone()));
        let items: Vec<Value> = (0..256).map(|i| {
            let mut lines = base_lines.clone();
            lines[i % 200] = format!("    v{} = a{} + {};\n", i % 200, i % 200, i + 1000);
            let src = lines.join("");
            json!({"source": src, "family": format!("fam_{}", i % 8), "base": base_hash, "score": 500 + i as i64, "baseline": 400, "output": format!("rs1:{i}"), "prior": "rs1:base", "elapsed_ms": 12})
        }).collect();
        let tmp = std::env::temp_dir().join(format!("bench-records-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&tmp);
        std::fs::create_dir_all(&tmp).unwrap();
        let db = tmp.join("p.sqlite3");
        {
            let conn = crate::sql_functions::open(&db).unwrap();
            conn.execute_batch("CREATE TABLE functions(id INTEGER PRIMARY KEY, best_source TEXT); INSERT INTO functions VALUES(1, ''); CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);").unwrap();
        }
        let mut conn = crate::deep_records::open(&db).unwrap();
        let t1 = Instant::now();
        let written = crate::deep_records::write(&mut conn, 1, "scope", &items, &bases).unwrap();
        let rec_ms = t1.elapsed().as_secs_f64() * 1000.0;
        eprintln!("BENCH deep_records::write (256 items, 200 lines): {rec_ms:.2}ms (written={written})");
        let _ = std::fs::remove_dir_all(&tmp);
    }

    #[test]
    fn score_bytes_matches_detailed_bytes_across_all_diff_kinds() {
        let cases: &[(&[u32], &[u32], bool)] = &[
            // exact match (both endians)
            (&[0x27bd_ffe8, 0x0085_1021, 0x03e0_0008, 0x0000_0000], &[0x27bd_ffe8, 0x0085_1021, 0x03e0_0008, 0x0000_0000], true),
            (&[0x27bd_ffe8, 0x0085_1021, 0x03e0_0008, 0x0000_0000], &[0x27bd_ffe8, 0x0085_1021, 0x03e0_0008, 0x0000_0000], false),
            // stack move + register move + meaning change
            (&[0x8fa2_0004, 0x0085_1021, 0xac82_0004], &[0x8fa2_0008, 0x0086_1821, 0xac82_0008], true),
            (&[0x8fa2_0004, 0x0085_1021, 0xac82_0004], &[0x8fa2_0008, 0x0086_1821, 0xac82_0008], false),
            // reorder + hidden encoding difference (addu vs daddu -> both disassemble as move)
            (&[0x0080_1021, 0xac82_0004], &[0xac82_0004, 0x0080_102d], true),
            // insertion and deletion
            (&[0x27bd_ffe8, 0x0085_1021, 0xac82_0004, 0x03e0_0008], &[0x27bd_ffe8, 0xac82_0004, 0x0000_0000, 0x0000_0000, 0x03e0_0008], true),
        ];
        for &(target_words, cand_words, big_endian) in cases {
            let req = functions(target_words, cand_words, big_endian);
            let prepared = PreparedComparison::from_value(&req["target"]).unwrap().unwrap();
            let cand_bytes = bytes(&req["candidate"]["code"]).unwrap();
            for align in [false, true] {
                for clean in [false, true] {
                    let (detailed_score, _rows) = prepared
                        .detailed_bytes(&cand_bytes, vec![], align, clean)
                        .unwrap()
                        .unwrap();
                    let score_only = prepared
                        .score_bytes(&cand_bytes, vec![], align, clean)
                        .unwrap()
                        .unwrap();
                    assert_eq!(score_only, detailed_score, "parity mismatch (be={big_endian}, align={align}, clean={clean})");
                }
            }
        }
    }
}
