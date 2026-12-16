//! Cross-game similarity, shingle indexing, ranking, and batch disassembly (`similarity` subcommand).
//!
//! Persistent newline-delimited JSON worker over stdin/stdout so Python's
//! `similarity.py`, `reuse_donors.py`, `similar_matches.py`, and `scoring.py:_disassemble`
//! offload MIPS shape extraction, shingle indexing (`add`/`estimate`/`query`/`best`),
//! mnemonic ranking (`rank`), and Capstone disassembly into Rust without holding the GIL
//! or paying per-function subprocess startup costs.

use std::cell::RefCell;
use std::collections::{HashMap, HashSet};
use std::io::{self, BufRead, Write};
use std::sync::LazyLock;

use capstone::prelude::*;
use capstone::InsnGroupType;
use regex::Regex;
use serde::Deserialize;
use serde_json::{json, Value};

use crate::matching_blocks::matching_blocks;

pub const MAX_OPS: usize = 800;
pub const SHINGLE: usize = 4;
pub const COMMON_SHINGLE: usize = 4000;

static MEMORY: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(-?0x[0-9a-f]+|-?\d+)?\((\$\w+)\)$").unwrap());
static LAST_NUMBER: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"-?0x[0-9a-f]+|\b\d+\b").unwrap());
static NUM_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)^-?(0x[0-9a-f]+|\d+)$").unwrap());

// ---------------------------------------------------------------------------
// Hex helpers
// ---------------------------------------------------------------------------

fn decode_hex(s: &str) -> Result<Vec<u8>, String> {
    if !s.len().is_multiple_of(2) {
        return Err("odd hex length".into());
    }
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len() / 2);
    for i in (0..bytes.len()).step_by(2) {
        let hi = hex_nibble(bytes[i]).ok_or_else(|| "invalid hex".to_string())?;
        let lo = hex_nibble(bytes[i + 1]).ok_or_else(|| "invalid hex".to_string())?;
        out.push((hi << 4) | lo);
    }
    Ok(out)
}

#[inline]
fn hex_nibble(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

// ---------------------------------------------------------------------------
// MIPS opcode shape extraction (exact parity with similarity.py:mips_shape)
// ---------------------------------------------------------------------------

pub fn mips_shape(code: &[u8], big_endian: bool) -> Vec<u32> {
    let n = (code.len() / 4).min(MAX_OPS);
    let mut out = Vec::with_capacity(n);
    for chunk in code[..n * 4].chunks_exact(4) {
        let w = if big_endian {
            u32::from_be_bytes([chunk[0], chunk[1], chunk[2], chunk[3]])
        } else {
            u32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]])
        };
        let op = w >> 26;
        let cls = if w == 0 {
            300
        } else if op == 0 {
            64 + (w & 63)
        } else if op == 1 {
            128 + ((w >> 16) & 31)
        } else if (16..=19).contains(&op) {
            160 + (op - 16) * 32 + ((w >> 21) & 31)
        } else {
            op
        };
        out.push(cls);
    }
    out
}

/// Extract unique 4-shingles from a shape.
/// Packs `(s0, s1, s2, s3)` losslessly when all values fit in `u16` (always true for
/// `mips_shape`, where values are in `0..=300`), and hashes arbitrary `u32` 4-tuples
/// with FNV-1a + tag bit when any element exceeds `u16::MAX`.
fn extract_shingles(shape: &[u32], scratch: &mut Vec<u64>) {
    scratch.clear();
    if shape.len() < SHINGLE {
        return;
    }
    let n = shape.len() - SHINGLE + 1;
    scratch.reserve(n);
    for w in shape.windows(SHINGLE) {
        let (a, b, c, d) = (w[0], w[1], w[2], w[3]);
        let key = if (a | b | c | d) <= 0xFFFF {
            (a as u64) | ((b as u64) << 16) | ((c as u64) << 32) | ((d as u64) << 48)
        } else {
            let mut h: u64 = 0xcbf2_9ce4_8422_2325;
            for v in [a, b, c, d] {
                h ^= v as u64;
                h = h.wrapping_mul(0x0000_0100_0000_01b3);
            }
            h
        };
        scratch.push(key);
    }
    scratch.sort_unstable();
    scratch.dedup();
}

/// Exact `difflib.SequenceMatcher(None, a[:MAX_OPS], b[:MAX_OPS], autojunk=False).ratio()`.
pub fn sequence_ratio(a: &[u32], b: &[u32]) -> f64 {
    let a = &a[..a.len().min(MAX_OPS)];
    let b = &b[..b.len().min(MAX_OPS)];
    if a.is_empty() || b.is_empty() {
        return 0.0;
    }
    let total = a.len() + b.len();
    let max_val = a
        .iter()
        .chain(b.iter())
        .copied()
        .max()
        .unwrap_or(0) as usize;
    let blocks = if max_val < 4096 {
        matching_blocks(a, b, max_val + 1)
    } else {
        // Remap sparse values into a compact alphabet.
        let mut map: HashMap<u32, u32> = HashMap::with_capacity(a.len() + b.len());
        let mut next = 0u32;
        let mut intern = |v: u32| -> u32 {
            *map.entry(v).or_insert_with(|| {
                let id = next;
                next += 1;
                id
            })
        };
        let ra: Vec<u32> = a.iter().map(|&v| intern(v)).collect();
        let rb: Vec<u32> = b.iter().map(|&v| intern(v)).collect();
        matching_blocks(&ra, &rb, next as usize)
    };
    let matches: usize = blocks.iter().map(|blk| blk.size).sum();
    (2.0 * matches as f64) / (total as f64)
}

// ---------------------------------------------------------------------------
// ShingleIndex (exact parity with similarity.py:ShingleIndex)
// ---------------------------------------------------------------------------

pub struct ShingleIndex {
    key_to_slot: HashMap<u32, u32>,
    keys: Vec<u32>,
    shapes: Vec<Vec<u32>>,
    counts: Vec<u32>,
    postings: HashMap<u64, Vec<u32>>,
    // Reusable scratch buffers for zero-allocation estimate/query inner loops.
    hits: Vec<u32>,
    touched: Vec<u32>,
    shingle_buf: Vec<u64>,
}

impl ShingleIndex {
    pub fn new() -> Self {
        Self {
            key_to_slot: HashMap::new(),
            keys: Vec::new(),
            shapes: Vec::new(),
            counts: Vec::new(),
            postings: HashMap::new(),
            hits: Vec::new(),
            touched: Vec::new(),
            shingle_buf: Vec::new(),
        }
    }

    pub fn add(&mut self, key: u32, shape: Vec<u32>) {
        if self.key_to_slot.contains_key(&key) {
            return;
        }
        let slot = self.keys.len() as u32;
        self.key_to_slot.insert(key, slot);
        self.keys.push(key);
        extract_shingles(&shape, &mut self.shingle_buf);
        self.counts.push(self.shingle_buf.len() as u32);
        for &g in &self.shingle_buf {
            self.postings.entry(g).or_default().push(slot);
        }
        self.shapes.push(shape);
        self.hits.push(0);
    }

    fn accumulate(&mut self, shape: &[u32]) -> usize {
        extract_shingles(shape, &mut self.shingle_buf);
        let mine_len = self.shingle_buf.len();
        if mine_len == 0 {
            return 0;
        }
        self.touched.clear();
        for &g in &self.shingle_buf {
            if let Some(post) = self.postings.get(&g) {
                if post.len() <= COMMON_SHINGLE {
                    for &slot in post {
                        let c = &mut self.hits[slot as usize];
                        if *c == 0 {
                            self.touched.push(slot);
                        }
                        *c += 1;
                    }
                }
            }
        }
        mine_len
    }

    fn clear_hits(&mut self) {
        for &slot in &self.touched {
            self.hits[slot as usize] = 0;
        }
        self.touched.clear();
    }

    pub fn estimate(&mut self, shape: &[u32]) -> f64 {
        let mine_len = self.accumulate(shape);
        if mine_len == 0 {
            return 0.0;
        }
        let mut best = 0.0f64;
        for &slot in &self.touched {
            let c = self.hits[slot as usize] as f64;
            let denom = mine_len.max(self.counts[slot as usize] as usize) as f64;
            let score = c / denom;
            if score > best {
                best = score;
            }
        }
        self.clear_hits();
        best
    }

    pub fn query(
        &mut self,
        shape: &[u32],
        top: usize,
        ratio: f64,
        eligible: Option<&HashSet<u32>>,
    ) -> Vec<u32> {
        if shape.len() < SHINGLE || top == 0 {
            return Vec::new();
        }
        let mine_len = self.accumulate(shape);
        if mine_len == 0 {
            return Vec::new();
        }
        let n = shape.len() as f64;
        let inv_ratio = if ratio > 0.0 { 1.0 / ratio } else { 0.0 };
        let mut ranked: Vec<(u32, u32)> = Vec::with_capacity(self.touched.len());
        for &slot in &self.touched {
            let len_k = self.shapes[slot as usize].len() as f64;
            if ratio > 0.0 {
                let r = len_k / n;
                if !(ratio <= r && r <= inv_ratio) {
                    continue;
                }
            }
            let key = self.keys[slot as usize];
            if let Some(allowed) = eligible {
                if !allowed.contains(&key) {
                    continue;
                }
            }
            ranked.push((self.hits[slot as usize], slot));
        }
        self.clear_hits();
        // Deterministic ordering: highest shared count first, then insertion order.
        ranked.sort_unstable_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
        ranked
            .into_iter()
            .take(top)
            .map(|(_, slot)| self.keys[slot as usize])
            .collect()
    }

    pub fn query_with_scores(
        &mut self,
        shape: &[u32],
        top: usize,
        ratio: f64,
        eligible: Option<&HashSet<u32>>,
    ) -> Vec<(u32, f64)> {
        let keys = self.query(shape, top, ratio, eligible);
        let mut out = Vec::with_capacity(keys.len());
        for key in keys {
            if let Some(&slot) = self.key_to_slot.get(&key) {
                let s = sequence_ratio(shape, &self.shapes[slot as usize]);
                out.push((key, s));
            }
        }
        out
    }

    pub fn best(
        &mut self,
        shape: &[u32],
        candidates: usize,
        ratio: f64,
        eligible: Option<&HashSet<u32>>,
    ) -> f64 {
        let keys = self.query(shape, candidates, ratio, eligible);
        let mut best_score = 0.0f64;
        for key in keys {
            if let Some(&slot) = self.key_to_slot.get(&key) {
                let s = sequence_ratio(shape, &self.shapes[slot as usize]);
                if s > best_score {
                    best_score = s;
                }
            }
        }
        best_score
    }
}

// ---------------------------------------------------------------------------
// Mnemonic ranking (exact parity with similarity.py:rank)
// ---------------------------------------------------------------------------

pub fn rank_mnemonics(
    target: &[String],
    candidates: &[(String, Vec<String>)],
    top: usize,
    floor: f64,
) -> Vec<(String, f64)> {
    if target.len() < 4 || top == 0 {
        return Vec::new();
    }
    let mut intern: HashMap<&str, u32> = HashMap::with_capacity(128);
    let mut next_id = 0u32;
    fn intern_str<'a>(map: &mut HashMap<&'a str, u32>, next_id: &mut u32, s: &'a str) -> u32 {
        if let Some(&id) = map.get(s) {
            id
        } else {
            let id = *next_id;
            *next_id += 1;
            map.insert(s, id);
            id
        }
    }
    let target_ids: Vec<u32> = target
        .iter()
        .map(|s| intern_str(&mut intern, &mut next_id, s.as_str()))
        .collect();
    let cand_ids: Vec<Vec<u32>> = candidates
        .iter()
        .map(|(_, ops)| {
            ops.iter()
                .map(|s| intern_str(&mut intern, &mut next_id, s.as_str()))
                .collect()
        })
        .collect();
    let alphabet = next_id as usize;

    let mut th = vec![0u32; alphabet];
    for &id in &target_ids {
        th[id as usize] += 1;
    }
    let na = (th.iter().map(|&v| (v as u64) * (v as u64)).sum::<u64>() as f64).sqrt();

    let tlen = target.len() as f64;
    let lo_ratio = 0.6f64;
    let hi_ratio = 1.0f64 / 0.6f64;

    let mut ch = vec![0u32; alphabet];
    let mut touched = Vec::with_capacity(64);
    let mut rough: Vec<(f64, usize)> = Vec::new();

    for (idx, ops) in cand_ids.iter().enumerate() {
        if ops.is_empty() {
            continue;
        }
        let r = (ops.len() as f64) / tlen;
        if !(lo_ratio <= r && r <= hi_ratio) {
            continue;
        }
        touched.clear();
        for &id in ops {
            let c = &mut ch[id as usize];
            if *c == 0 {
                touched.push(id);
            }
            *c += 1;
        }
        let mut dot = 0u64;
        let mut nb_sq = 0u64;
        for &id in &touched {
            let bv = ch[id as usize] as u64;
            let av = th[id as usize] as u64;
            dot += av * bv;
            nb_sq += bv * bv;
            ch[id as usize] = 0;
        }
        let nb = (nb_sq as f64).sqrt();
        let cos = if na > 0.0 && nb > 0.0 {
            (dot as f64) / (na * nb)
        } else {
            0.0
        };
        if cos >= floor {
            rough.push((cos, idx));
        }
    }

    // Mirror Python's `rough.sort(reverse=True)` on `(c, name)`.
    rough.sort_by(|a, b| {
        b.0.total_cmp(&a.0)
            .then_with(|| candidates[b.1].0.cmp(&candidates[a.1].0))
    });

    let mut exact: Vec<(usize, f64)> = Vec::new();
    for &(_, idx) in rough.iter().take(150) {
        let s = sequence_ratio(&target_ids, &cand_ids[idx]);
        if s >= floor {
            exact.push((idx, s));
        }
    }
    // Mirror Python's stable `exact.sort(key=lambda x: -x[1])`.
    exact.sort_by(|a, b| b.1.total_cmp(&a.1));
    exact
        .into_iter()
        .take(top)
        .map(|(idx, s)| (candidates[idx].0.clone(), s))
        .collect()
}

// ---------------------------------------------------------------------------
// Capstone disassembly (exact parity with scoring.py:_disassemble for MIPS/ARM/Thumb)
// ---------------------------------------------------------------------------

#[derive(Deserialize)]
struct RelocInput {
    offset: i64,
    #[serde(rename = "type")]
    kind: i64,
    symbol: String,
    addend: i64,
}

#[derive(Deserialize)]
struct DisasmItem {
    arch: String,
    big_endian: bool,
    code_hex: String,
    #[serde(default)]
    relocs: Vec<RelocInput>,
}

type DisasmInsn = (i64, usize, String, String);

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
enum DecoderKind {
    MipsBe,
    MipsLe,
    ArmLe,
    ThumbLe,
}

impl DecoderKind {
    fn from_arch(arch: &str, big_endian: bool) -> Option<Self> {
        match (arch, big_endian) {
            ("mips", true) => Some(Self::MipsBe),
            ("mips", false) => Some(Self::MipsLe),
            ("arm", false) => Some(Self::ArmLe),
            ("thumb", false) => Some(Self::ThumbLe),
            _ => None,
        }
    }

    fn build(self, detail: bool) -> Result<Capstone, String> {
        let mut decoder = match self {
            Self::MipsBe => Capstone::new()
                .mips()
                .mode(arch::mips::ArchMode::Mips64)
                .endian(capstone::Endian::Big)
                .detail(detail)
                .build(),
            Self::MipsLe => Capstone::new()
                .mips()
                .mode(arch::mips::ArchMode::Mips64)
                .endian(capstone::Endian::Little)
                .detail(detail)
                .build(),
            Self::ArmLe => Capstone::new()
                .arm()
                .mode(arch::arm::ArchMode::Arm)
                .endian(capstone::Endian::Little)
                .detail(detail)
                .build(),
            Self::ThumbLe => Capstone::new()
                .arm()
                .mode(arch::arm::ArchMode::Thumb)
                .endian(capstone::Endian::Little)
                .detail(detail)
                .build(),
        }
        .map_err(|e| e.to_string())?;
        decoder.set_skipdata(true).map_err(|e| e.to_string())?;
        Ok(decoder)
    }
}

thread_local! {
    static DECODERS_PLAIN: RefCell<HashMap<DecoderKind, Capstone>> = RefCell::new(HashMap::new());
    static DECODERS_DETAIL: RefCell<HashMap<DecoderKind, Capstone>> = RefCell::new(HashMap::new());
}

fn with_decoder<R>(
    kind: DecoderKind,
    detail: bool,
    f: impl FnOnce(&Capstone) -> Result<R, String>,
) -> Result<R, String> {
    let slot = if detail { &DECODERS_DETAIL } else { &DECODERS_PLAIN };
    slot.with(|cell| {
        let mut map = cell.borrow_mut();
        if !map.contains_key(&kind) {
            let built = kind.build(detail)?;
            map.insert(kind, built);
        }
        f(map.get(&kind).unwrap())
    })
}

fn is_jump_insn(kind: DecoderKind, bytes: &[u8], address: u64) -> Result<bool, String> {
    with_decoder(kind, true, |decoder| {
        let decoded = decoder
            .disasm_count(bytes, address, 1)
            .map_err(|e| e.to_string())?;
        let Some(insn) = decoded.iter().next() else {
            return Ok(false);
        };
        Ok(decoder
            .insn_detail(insn)
            .map_err(|e| e.to_string())?
            .groups()
            .iter()
            .any(|g| g.0 == InsnGroupType::CS_GRP_JUMP as u8))
    })
}

fn suffix(value: i64) -> String {
    if value < 0 {
        format!("-0x{:x}", value.unsigned_abs())
    } else if value > 0 {
        format!("+0x{value:x}")
    } else {
        String::new()
    }
}

fn mips_halves(hi: i64, lo: i64, original: i64) -> i64 {
    if hi.max(lo) > 0xFFFF {
        return original;
    }
    (hi << 16) + if lo & 0x8000 != 0 { lo - 0x10000 } else { lo }
}

fn mips_reloc_names(relocs: &[RelocInput]) -> HashMap<i64, String> {
    let mut names = HashMap::new();
    let mut next_low: HashMap<&str, i64> = HashMap::new();
    for (i, r) in relocs.iter().enumerate().rev() {
        if r.kind == 6 {
            next_low.insert(r.symbol.as_str(), r.addend);
        } else if r.kind == 5 {
            let lo = next_low.get(r.symbol.as_str()).copied().unwrap_or(0);
            names.insert(
                i,
                format!(
                    "%hi({}{})",
                    r.symbol,
                    suffix(mips_halves(r.addend, lo, r.addend))
                ),
            );
        }
    }
    let mut prev_high: HashMap<&str, i64> = HashMap::new();
    let mut out = HashMap::new();
    for (i, r) in relocs.iter().enumerate() {
        let name = match r.kind {
            4 => format!("{}{}", r.symbol, suffix(r.addend << 2)),
            5 => {
                prev_high.insert(r.symbol.as_str(), r.addend);
                names.remove(&i).expect("one name per HI16")
            }
            6 => {
                let hi = prev_high.get(r.symbol.as_str()).copied().unwrap_or(0);
                format!(
                    "%lo({}{})",
                    r.symbol,
                    suffix(mips_halves(hi, r.addend, r.addend))
                )
            }
            7 => format!("%gp_rel({})", r.symbol),
            _ => continue,
        };
        out.insert(r.offset, name);
    }
    out
}

fn mips_symbolize(ops: &str, name: &str) -> String {
    if name.starts_with('%') {
        if let Some(cap) = MEMORY.captures(ops) {
            let start = cap.get(0).unwrap().start();
            return format!("{}{name}({})", &ops[..start], &cap[2]);
        }
    }
    if let Some(m) = LAST_NUMBER.find_iter(ops).last() {
        return format!("{}{name}{}", &ops[..m.start()], &ops[m.end()..]);
    }
    if ops.is_empty() {
        name.to_owned()
    } else {
        format!("{ops}, {name}")
    }
}

fn generic_symbolize(ops: &str, target: &str) -> String {
    if let Some(m) = LAST_NUMBER.find_iter(ops).last() {
        return format!("{}{target}{}", &ops[..m.start()], &ops[m.end()..]);
    }
    if ops.is_empty() {
        target.to_owned()
    } else {
        format!("{ops} {target}").trim().to_owned()
    }
}

fn relative_jump(target: &str, address: i64) -> Result<String, String> {
    let trimmed = target.trim();
    let negative = trimmed.starts_with('-');
    let unsigned = trimmed.trim_start_matches('-');
    let hex_part = unsigned
        .strip_prefix("0x")
        .or_else(|| unsigned.strip_prefix("0X"))
        .unwrap_or(unsigned);
    let mag = i64::from_str_radix(hex_part, 16).map_err(|e| e.to_string())?;
    let val = if negative { -mag } else { mag };
    let delta = val - address;
    if delta < 0 {
        Ok(format!(".L-{:x}", delta.unsigned_abs()))
    } else {
        Ok(format!(".L{delta:x}"))
    }
}

fn disassemble_one(item: &DisasmItem) -> Result<Vec<DisasmInsn>, String> {
    let kind = DecoderKind::from_arch(&item.arch, item.big_endian)
        .ok_or_else(|| format!("unsupported arch: {}:{}", item.arch, item.big_endian))?;
    let code = decode_hex(&item.code_hex)?;
    let is_mips = item.arch == "mips";

    let mips_names = if is_mips && !item.relocs.is_empty() {
        mips_reloc_names(&item.relocs)
    } else {
        HashMap::new()
    };
    let mut reloc_at: HashMap<i64, usize> = HashMap::with_capacity(item.relocs.len());
    for (i, r) in item.relocs.iter().enumerate() {
        reloc_at.entry(r.offset).or_insert(i);
    }

    with_decoder(kind, false, |decoder| {
        let decoded = decoder.disasm_all(&code, 0).map_err(|e| e.to_string())?;
        let mut out = Vec::with_capacity(decoded.len());
        for insn in decoded.iter() {
            let offset = insn.address() as i64;
            let bytes = insn.bytes();
            let size = bytes.len();
            let mnemonic = insn.mnemonic().unwrap_or("").to_owned();
            let raw_ops = insn.op_str().unwrap_or("");
            let reloc = if reloc_at.is_empty() {
                None
            } else {
                (offset..offset + size as i64)
                    .filter_map(|off| reloc_at.get(&off))
                    .min()
                    .map(|&idx| &item.relocs[idx])
            };
            let operands = if let Some(rel) = reloc {
                if let Some(name) = mips_names.get(&rel.offset) {
                    mips_symbolize(raw_ops, name)
                } else {
                    let target = format!("<{}{}>", rel.symbol, suffix(rel.addend));
                    generic_symbolize(raw_ops, &target)
                }
            } else if insn.id().0 != 0
                && NUM_RE.is_match(raw_ops.trim())
                && is_jump_insn(kind, bytes, insn.address())?
            {
                relative_jump(raw_ops, offset)?
            } else {
                raw_ops.to_owned()
            };
            out.push((offset, size, mnemonic, operands));
        }
        Ok(out)
    })
}

// ---------------------------------------------------------------------------
// NDJSON stdio server
// ---------------------------------------------------------------------------

#[derive(Deserialize)]
#[serde(tag = "cmd", rename_all = "snake_case")]
enum Command {
    CreateIndex,
    DropIndex {
        index: u64,
    },
    AddBatch {
        index: u64,
        items: Vec<(u32, Vec<u32>)>,
    },
    AddMipsBatch {
        index: u64,
        big_endian: bool,
        items: Vec<(u32, String)>,
    },
    EstimateBatch {
        index: u64,
        shapes: Vec<Vec<u32>>,
    },
    EstimateMipsBatch {
        index: u64,
        big_endian: bool,
        codes: Vec<String>,
    },
    Query {
        index: u64,
        shape: Vec<u32>,
        top: usize,
        #[serde(default = "default_ratio")]
        ratio: f64,
        #[serde(default)]
        eligible: Option<Vec<u32>>,
        #[serde(default)]
        with_scores: bool,
    },
    QueryMips {
        index: u64,
        code_hex: String,
        big_endian: bool,
        top: usize,
        #[serde(default = "default_ratio")]
        ratio: f64,
        #[serde(default)]
        eligible: Option<Vec<u32>>,
        #[serde(default)]
        with_scores: bool,
    },
    Best {
        index: u64,
        shape: Vec<u32>,
        #[serde(default = "default_candidates")]
        candidates: usize,
        #[serde(default = "default_ratio")]
        ratio: f64,
        #[serde(default)]
        eligible: Option<Vec<u32>>,
    },
    BestMips {
        index: u64,
        code_hex: String,
        big_endian: bool,
        #[serde(default = "default_candidates")]
        candidates: usize,
        #[serde(default = "default_ratio")]
        ratio: f64,
        #[serde(default)]
        eligible: Option<Vec<u32>>,
    },
    Rank {
        target: Vec<String>,
        candidates: Vec<(String, Vec<String>)>,
        top: usize,
        floor: f64,
    },
    MipsShapeBatch {
        big_endian: bool,
        codes: Vec<String>,
    },
    DisassembleBatch {
        items: Vec<DisasmItem>,
    },
    /// `similar_matches._aligned_prints`: pair same-kind relocations inside aligned runs of at least three
    /// instructions. `a`/`b` are the two functions' mnemonics, interned to `0..alphabet` by the caller.
    AlignedRelocs {
        a: Vec<u32>,
        b: Vec<u32>,
        alphabet: usize,
        source: Vec<(i64, i64, i64)>,
        other: Vec<(i64, i64, i64)>,
    },
    /// Keep a header for `donor_source` (donor_source.rs), by the caller's digest of it.
    PutHeader {
        digest: String,
        text: String,
    },
    /// `twins._declared(header_a, header_b, names, a_name) + twins.apply(source, names)`.
    DonorSource {
        header_a: String,
        header_b: String,
        names: Vec<(String, String)>,
        a_name: String,
        source: String,
    },
    Shutdown,
}

fn default_ratio() -> f64 {
    0.75
}

fn default_candidates() -> usize {
    6
}

fn to_eligible(v: Option<Vec<u32>>) -> Option<HashSet<u32>> {
    v.map(|ids| ids.into_iter().collect())
}

/// Exact twin of `similar_matches._aligned_prints` (difflib's matching blocks, autojunk off).
pub fn aligned_relocs(
    a: &[u32],
    b: &[u32],
    alphabet: usize,
    source: &[(i64, i64, i64)],
    other: &[(i64, i64, i64)],
) -> (Vec<i64>, Vec<i64>) {
    let mut by_place: HashMap<(i64, i64), i64> = HashMap::with_capacity(other.len());
    for &(offset, kind, address) in other {
        by_place.insert((offset, kind), address); // later entries win, as in a dict
    }
    let (mut left, mut right) = (Vec::new(), Vec::new());
    if a.is_empty() || b.is_empty() || a.iter().chain(b).any(|&v| v as usize >= alphabet) {
        return (left, right);
    }
    for block in crate::matching_blocks::matching_blocks(a, b, alphabet) {
        // One coincidental load/call between changed instructions is weak evidence.
        if block.size < 3 {
            continue;
        }
        let (start, end) = (block.a as i64, (block.a + block.size) as i64);
        for &(offset, kind, address) in source {
            let (index, remainder) = (offset.div_euclid(4), offset.rem_euclid(4));
            if start <= index && index < end {
                let place = ((index + block.b as i64 - start) * 4 + remainder, kind);
                if let Some(&target) = by_place.get(&place) {
                    left.push(address);
                    right.push(target);
                }
            }
        }
    }
    (left, right)
}

pub fn serve(args: &[String]) -> i32 {
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!(
            "decomp-mcp-gateway similarity: persistent NDJSON worker for shingle indexing, similarity ranking, and disassembly.\n\
             Commands: create_index, drop_index, add_batch, add_mips_batch, estimate_batch, estimate_mips_batch, \
             query, query_mips, best, best_mips, rank, mips_shape_batch, disassemble_batch, aligned_relocs, put_header, donor_source, shutdown"
        );
        return 0;
    }

    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    let mut indexes: HashMap<u64, ShingleIndex> = HashMap::new();
    let mut headers = crate::donor_source::Headers::default();
    let mut next_index_id: u64 = 1;

    for line in stdin.lock().lines() {
        let Ok(line) = line else {
            break;
        };
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let reply: Value = match serde_json::from_str::<Command>(trimmed) {
            Err(err) => json!({"ok": false, "error": format!("invalid request: {err}")}),
            Ok(Command::Shutdown) => {
                let _ = writeln!(out, "{{\"ok\":true}}");
                let _ = out.flush();
                break;
            }
            Ok(Command::AlignedRelocs { a, b, alphabet, source, other }) => {
                let (left, right) = aligned_relocs(&a, &b, alphabet, &source, &other);
                json!({"ok": true, "left": left, "right": right})
            }
            Ok(Command::PutHeader { digest, text }) => {
                headers.put(digest, text);
                json!({"ok": true})
            }
            Ok(Command::DonorSource { header_a, header_b, names, a_name, source }) => {
                match (headers.get(&header_a), headers.get(&header_b)) {
                    (Some(a), Some(b)) => json!({"ok": true, "source":
                        crate::donor_source::declared(a, b, &names, &a_name) + &crate::donor_source::apply(&source, &names)}),
                    _ => json!({"ok": false, "error": "missing header"}),
                }
            }
            Ok(Command::CreateIndex) => {
                let id = next_index_id;
                next_index_id += 1;
                indexes.insert(id, ShingleIndex::new());
                json!({"ok": true, "index": id})
            }
            Ok(Command::DropIndex { index }) => {
                indexes.remove(&index);
                json!({"ok": true})
            }
            Ok(Command::AddBatch { index, items }) => {
                if let Some(idx) = indexes.get_mut(&index) {
                    for (key, shape) in items {
                        idx.add(key, shape);
                    }
                    json!({"ok": true})
                } else {
                    json!({"ok": false, "error": "unknown index"})
                }
            }
            Ok(Command::AddMipsBatch {
                index,
                big_endian,
                items,
            }) => {
                if let Some(idx) = indexes.get_mut(&index) {
                    let mut err_msg = None;
                    for (key, hex_code) in items {
                        match decode_hex(&hex_code) {
                            Ok(bytes) => {
                                let shape = mips_shape(&bytes, big_endian);
                                if !shape.is_empty() {
                                    idx.add(key, shape);
                                }
                            }
                            Err(e) => {
                                err_msg = Some(e);
                                break;
                            }
                        }
                    }
                    match err_msg {
                        Some(e) => json!({"ok": false, "error": e}),
                        None => json!({"ok": true}),
                    }
                } else {
                    json!({"ok": false, "error": "unknown index"})
                }
            }
            Ok(Command::EstimateBatch { index, shapes }) => {
                if let Some(idx) = indexes.get_mut(&index) {
                    let scores: Vec<f64> = shapes.iter().map(|s| idx.estimate(s)).collect();
                    json!({"ok": true, "scores": scores})
                } else {
                    json!({"ok": false, "error": "unknown index"})
                }
            }
            Ok(Command::EstimateMipsBatch {
                index,
                big_endian,
                codes,
            }) => {
                if let Some(idx) = indexes.get_mut(&index) {
                    let mut scores = Vec::with_capacity(codes.len());
                    let mut err_msg = None;
                    for hex_code in codes {
                        match decode_hex(&hex_code) {
                            Ok(bytes) => {
                                let shape = mips_shape(&bytes, big_endian);
                                scores.push(idx.estimate(&shape));
                            }
                            Err(e) => {
                                err_msg = Some(e);
                                break;
                            }
                        }
                    }
                    match err_msg {
                        Some(e) => json!({"ok": false, "error": e}),
                        None => json!({"ok": true, "scores": scores}),
                    }
                } else {
                    json!({"ok": false, "error": "unknown index"})
                }
            }
            Ok(Command::Query {
                index,
                shape,
                top,
                ratio,
                eligible,
                with_scores,
            }) => {
                if let Some(idx) = indexes.get_mut(&index) {
                    let allowed = to_eligible(eligible);
                    if with_scores {
                        let hits = idx.query_with_scores(&shape, top, ratio, allowed.as_ref());
                        json!({"ok": true, "hits": hits})
                    } else {
                        let keys = idx.query(&shape, top, ratio, allowed.as_ref());
                        json!({"ok": true, "keys": keys})
                    }
                } else {
                    json!({"ok": false, "error": "unknown index"})
                }
            }
            Ok(Command::QueryMips {
                index,
                code_hex,
                big_endian,
                top,
                ratio,
                eligible,
                with_scores,
            }) => {
                if let Some(idx) = indexes.get_mut(&index) {
                    match decode_hex(&code_hex) {
                        Ok(bytes) => {
                            let shape = mips_shape(&bytes, big_endian);
                            let allowed = to_eligible(eligible);
                            if with_scores {
                                let hits =
                                    idx.query_with_scores(&shape, top, ratio, allowed.as_ref());
                                json!({"ok": true, "hits": hits})
                            } else {
                                let keys = idx.query(&shape, top, ratio, allowed.as_ref());
                                json!({"ok": true, "keys": keys})
                            }
                        }
                        Err(e) => json!({"ok": false, "error": e}),
                    }
                } else {
                    json!({"ok": false, "error": "unknown index"})
                }
            }
            Ok(Command::Best {
                index,
                shape,
                candidates,
                ratio,
                eligible,
            }) => {
                if let Some(idx) = indexes.get_mut(&index) {
                    let allowed = to_eligible(eligible);
                    let score = idx.best(&shape, candidates, ratio, allowed.as_ref());
                    json!({"ok": true, "score": score})
                } else {
                    json!({"ok": false, "error": "unknown index"})
                }
            }
            Ok(Command::BestMips {
                index,
                code_hex,
                big_endian,
                candidates,
                ratio,
                eligible,
            }) => {
                if let Some(idx) = indexes.get_mut(&index) {
                    match decode_hex(&code_hex) {
                        Ok(bytes) => {
                            let shape = mips_shape(&bytes, big_endian);
                            let allowed = to_eligible(eligible);
                            let score = idx.best(&shape, candidates, ratio, allowed.as_ref());
                            json!({"ok": true, "score": score})
                        }
                        Err(e) => json!({"ok": false, "error": e}),
                    }
                } else {
                    json!({"ok": false, "error": "unknown index"})
                }
            }
            Ok(Command::Rank {
                target,
                candidates,
                top,
                floor,
            }) => {
                let ranked = rank_mnemonics(&target, &candidates, top, floor);
                json!({"ok": true, "ranked": ranked})
            }
            Ok(Command::MipsShapeBatch { big_endian, codes }) => {
                let mut shapes = Vec::with_capacity(codes.len());
                let mut err_msg = None;
                for hex_code in codes {
                    match decode_hex(&hex_code) {
                        Ok(bytes) => shapes.push(mips_shape(&bytes, big_endian)),
                        Err(e) => {
                            err_msg = Some(e);
                            break;
                        }
                    }
                }
                match err_msg {
                    Some(e) => json!({"ok": false, "error": e}),
                    None => json!({"ok": true, "shapes": shapes}),
                }
            }
            Ok(Command::DisassembleBatch { items }) => {
                let mut results = Vec::with_capacity(items.len());
                let mut err_msg = None;
                for item in &items {
                    match disassemble_one(item) {
                        Ok(insns) => results.push(insns),
                        Err(e) => {
                            err_msg = Some(e);
                            break;
                        }
                    }
                }
                match err_msg {
                    Some(e) => json!({"ok": false, "error": e}),
                    None => json!({"ok": true, "results": results}),
                }
            }
        };

        if serde_json::to_writer(&mut out, &reply).is_err()
            || out.write_all(b"\n").is_err()
            || out.flush().is_err()
        {
            break;
        }
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pack_be(words: &[u32]) -> Vec<u8> {
        let mut out = Vec::with_capacity(words.len() * 4);
        for &w in words {
            out.extend_from_slice(&w.to_be_bytes());
        }
        out
    }

    #[test]
    fn mips_shape_matches_python_classes() {
        // nop, jr $ra (SPECIAL func=8), bltz (REGIMM rt=0), mfc0 (COP0 rs=0), addiu (op=9)
        let code = pack_be(&[
            0x0000_0000,
            0x03E0_0008,
            0x0480_0001,
            0x4002_6000,
            0x2482_0001,
        ]);
        assert_eq!(mips_shape(&code, true), vec![300, 72, 128, 160, 9]);
    }

    #[test]
    fn shingle_index_add_estimate_query_best() {
        let body: Vec<u32> = (1..30u32).map(|i| 0x2482_0000 | i).collect();
        let mut alike_words = body.clone();
        alike_words.extend_from_slice(&[0x03E0_0008, 0]);
        let mut other_words: Vec<u32> = (0..30u32).map(|i| 0x8C82_0000 | i).collect();
        other_words.extend_from_slice(&[0x03E0_0008, 0]);

        let alike = mips_shape(&pack_be(&alike_words), true);
        let other = mips_shape(&pack_be(&other_words), true);

        let mut idx = ShingleIndex::new();
        idx.add(1, other.clone());
        idx.add(2, alike.clone());

        assert_eq!(idx.query(&alike, 5, 0.75, None)[0], 2);
        assert_eq!(idx.best(&alike, 6, 0.75, None), 1.0);
        assert_eq!(idx.estimate(&alike), 1.0);

        let mut mixed = other[..4].to_vec();
        mixed.extend_from_slice(&alike[4..]);
        assert!(idx.estimate(&mixed) < 1.0);
        assert!(idx.estimate(&mixed) > 0.0);
    }

    #[test]
    fn rank_mnemonics_parity() {
        let target: Vec<String> = ["addiu", "sw", "lw", "addu", "jr", "nop"]
            .iter()
            .map(|s| (*s).to_string())
            .collect();
        let cands = vec![
            (
                "exact".to_string(),
                ["addiu", "sw", "lw", "addu", "jr", "nop"]
                    .iter()
                    .map(|s| (*s).to_string())
                    .collect(),
            ),
            (
                "diff".to_string(),
                ["lui", "ori", "mul", "div", "mflo", "nop"]
                    .iter()
                    .map(|s| (*s).to_string())
                    .collect(),
            ),
        ];
        let ranked = rank_mnemonics(&target, &cands, 5, 0.6);
        assert_eq!(ranked.len(), 1);
        assert_eq!(ranked[0].0, "exact");
        assert_eq!(ranked[0].1, 1.0);
    }

    #[test]
    fn disassemble_mips_and_relative_jump() {
        // 0x00: beq $a0, $zero, +8 (target 0x0c)
        // 0x04: nop
        // 0x08: j 0x10 (bare numeric jump operand -> triggers is_jump_insn!)
        // 0x0c: jr $ra
        let code = pack_be(&[0x1080_0002, 0x0000_0000, 0x0800_0004, 0x03E0_0008]);
        let mut hex = String::new();
        for b in &code {
            hex.push_str(&format!("{b:02x}"));
        }
        let item = DisasmItem {
            arch: "mips".into(),
            big_endian: true,
            code_hex: hex,
            relocs: vec![],
        };
        let insns = disassemble_one(&item).unwrap();
        assert_eq!(insns.len(), 4);
        assert_eq!(insns[0].2, "beqz");
        assert_eq!(insns[2].2, "j");
        assert_eq!(insns[2].3, ".L8");
        assert_eq!(insns[3].2, "jr");
        assert_eq!(insns[3].3, "$ra");

        // Relative jump formatting matches Python's `_relative_jump`.
        assert_eq!(relative_jump("0x664", 0x648).unwrap(), ".L1c");
        assert_eq!(relative_jump("0x640", 0x658).unwrap(), ".L-18");
    }
}
