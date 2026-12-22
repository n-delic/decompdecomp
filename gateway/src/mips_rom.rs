//! Bind and verify MIPS ELF candidates against a ROM image supplied by the pack reader.

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::fmt::Write;

use serde::Deserialize;
use serde_json::{json, Value};

use crate::mips_diff::Reloc as DiffReloc;
use crate::mips_elf::{self, Elf, Reference, Symbol};
use crate::mips_link::{bytes, patch};

mod data;
pub use data::link_data;

pub const VERSION: u64 = 4;
type Key = (usize, i64);
type Read = (i64, usize, Option<String>);

pub trait Reader {
    async fn ask(&mut self, request: Value) -> Result<Value, String>;

    async fn read_bytes(&mut self, address: i64, size: usize) -> Result<Option<Vec<u8>>, String> {
        let value = self.ask(json!({"read": [address, size]})).await?;
        if value.is_null() {
            Ok(None)
        } else {
            Ok(Some(bytes(&value)?))
        }
    }

    /// The bytes loaded with the function's own code (match.data_read), where the reader can tell.
    async fn read_own(&mut self, address: i64, size: usize) -> Result<Option<Vec<u8>>, String> {
        let value = self.ask(json!({"own_read": [address, size]})).await?;
        if value.is_null() {
            Ok(None)
        } else {
            Ok(Some(bytes(&value)?))
        }
    }

    async fn resolve_name(&mut self, name: &str) -> Result<Option<i64>, String> {
        Ok(self.ask(json!({"resolve": name})).await?.as_i64())
    }

    async fn name_at(&mut self, address: i64) -> Result<(String, i64), String> {
        serde_json::from_value(self.ask(json!({"name_at": address})).await?)
            .map_err(|error| error.to_string())
    }

    async fn label(&mut self, address: i64) -> Result<String, String> {
        let value = self.ask(json!({"label": address})).await?;
        value.as_str().map(str::to_owned).ok_or_else(|| "missing ROM data label".into())
    }

    async fn library_name(&mut self, name: &str) -> Result<bool, String> {
        Ok(self.ask(json!({"library_name": name})).await?.as_bool() == Some(true))
    }

    async fn next_start(&mut self, address: i64) -> Result<Option<i64>, String> {
        Ok(self.ask(json!({"next_start": address})).await?.as_i64())
    }
}

#[derive(Deserialize)]
struct Target {
    name: String,
    vram: i64,
    code: String,
    big_endian: bool,
    gp: i64,
    relocs: Vec<(i64, u8, i64)>,
}

pub(crate) struct PreparedTarget {
    target: Target,
    target_code: Vec<u8>,
    target_at: BTreeMap<i64, (u8, i64)>,
}

impl PreparedTarget {
    pub(crate) fn from_value(value: &Value) -> Result<Self, String> {
        let target: Target =
            serde_json::from_value(value.clone()).map_err(|error| error.to_string())?;
        let target_code = bytes(&json!(target.code))?;
        let target_at = target
            .relocs
            .iter()
            .map(|&(at, kind, address)| (at, (kind, address)))
            .collect();
        Ok(Self {
            target,
            target_code,
            target_at,
        })
    }
}

pub(crate) struct LinkedBytes {
    pub(crate) code: Vec<u8>,
    pub(crate) linked: Vec<u8>,
    pub(crate) relocs: Vec<DiffReloc>,
    pub(crate) exact: bool,
    pub(crate) problems: Vec<String>,
}

struct Datum {
    address: i64,
    width: Option<usize>,
}

struct Linker<'a, R> {
    elf: &'a Elf<'a>,
    symbols: &'a [Symbol<'a>],
    target: &'a Target,
    symbol_name: &'a str,
    target_code: &'a [u8],
    code: &'a [u8],
    function_section: usize,
    metadata: &'a crate::mips_ecoff::Procedures<'a>,
    target_at: &'a BTreeMap<i64, (u8, i64)>,
    record_required: bool,
    reader: &'a mut R,
    sections: HashMap<usize, Vec<(usize, u8, Symbol<'a>)>>,
    bindings: HashMap<String, Option<i64>>,
    bases: HashMap<usize, i64>,
    library: HashMap<String, i64>,
    placements: BTreeMap<Key, i64>,
    data: BTreeMap<Key, Datum>,
    data_order: Vec<Key>,
    /// Data only a `%hi` has placed so far: a `%lo` with the same upper half may still move it.
    hi_placed: BTreeSet<Key>,
    /// Data placed where only the ROM's code says it is (#335): a table there with no ROM bytes is a problem.
    unnamed: BTreeSet<Key>,
    problems: Vec<String>,
    required: Vec<Read>,
    mismatches: Vec<Value>,
}

pub(crate) fn hex(data: &[u8]) -> String {
    let mut encoded = String::with_capacity(data.len() * 2);
    for byte in data {
        write!(encoded, "{byte:02x}").expect("writing to a string");
    }
    encoded
}

fn wrapped(value: i64) -> i64 {
    i64::from(value as u32)
}

/// SPECIAL's add/addu/sub/subu/dadd/daddu/dsub/dsubu: a table's address is indexed with one of these before its load.
const ADDS: [u32; 8] = [0x20, 0x21, 0x22, 0x23, 0x2c, 0x2d, 0x2e, 0x2f];
/// addi/addiu/daddi/daddiu.
const ADDI: [u32; 4] = [0x08, 0x09, 0x18, 0x19];
const LUI: u32 = 0x0f;

/// Whether `word` adds a register to `reg` (`addu $reg,$reg,$idx`, `addiu $reg,$reg,4`), as rom/match.py's `_adds`.
fn adds(word: u32, reg: u32) -> bool {
    if word >> 26 == 0 {
        return (word >> 11) & 0x1f == reg && ADDS.contains(&(word & 0x3f));
    }
    ADDI.contains(&(word >> 26)) && (word >> 16) & 0x1f == reg
}

fn same_symbol(a: &Reference, b: &Reference) -> bool {
    a.symbol == b.symbol && a.section == b.section
}

fn width(op: u32) -> Option<usize> {
    match op {
        0x20 | 0x24 | 0x28 => Some(1),
        0x21 | 0x25 | 0x29 => Some(2),
        0x23 | 0x27 | 0x2b | 0x31 | 0x39 | 0x32 | 0x3a => Some(4),
        0x35 | 0x3d | 0x37 | 0x3f => Some(8),
        0x1e | 0x1f | 0x36 | 0x3e => Some(16),
        _ => None,
    }
}

impl<'a, R: Reader> Linker<'a, R> {
    #[allow(clippy::too_many_arguments)]
    fn new(
        elf: &'a Elf<'a>,
        symbols: &'a [Symbol<'a>],
        target: &'a Target,
        symbol_name: &'a str,
        target_code: &'a [u8],
        target_at: &'a BTreeMap<i64, (u8, i64)>,
        code: &'a [u8],
        function_section: usize,
        metadata: &'a crate::mips_ecoff::Procedures<'a>,
        reader: &'a mut R,
        record_required: bool,
    ) -> Self {
        Self {
            elf,
            symbols,
            target,
            symbol_name,
            target_code,
            code,
            function_section,
            metadata,
            target_at,
            record_required,
            reader,
            sections: HashMap::new(),
            bindings: HashMap::new(),
            bases: HashMap::new(),
            library: HashMap::new(),
            placements: BTreeMap::new(),
            data: BTreeMap::new(),
            data_order: Vec::new(),
            unnamed: BTreeSet::new(),
            hi_placed: BTreeSet::new(),
            problems: Vec::new(),
            required: Vec::new(),
            mismatches: Vec::new(),
        }
    }

    fn problem(&mut self, text: String) {
        if !self.problems.contains(&text) {
            self.problems.push(text);
        }
    }

    async fn read(
        &mut self,
        address: i64,
        size: usize,
        required: bool,
    ) -> Result<Option<Vec<u8>>, String> {
        let data = self.reader.read_bytes(address, size).await?;
        if required && self.record_required {
            self.required
                .push((address, size, data.as_deref().map(hex)));
        }
        Ok(data)
    }

    async fn resolve(&mut self, name: &str) -> Result<Option<i64>, String> {
        if let Some(address) = self.bindings.get(name) {
            return Ok(*address);
        }
        let address = self.reader.resolve_name(name).await?;
        self.bindings.insert(name.to_owned(), address);
        Ok(address)
    }

    async fn require_symbol(&mut self, name: &str) -> Result<Option<i64>, String> {
        let address = self.resolve(name).await?;
        if address.is_none() {
            self.problem(format!("`{name}` is not a known symbol. Use the name the assembly shows (like D_80012340 or func_80001234), or give that address this name first with rename_symbol."));
        }
        Ok(address)
    }

    fn section_name(&self, index: usize) -> Result<&str, String> {
        self.elf
            .section_name(index)
            .ok_or_else(|| "invalid MIPS data section name".into())
    }

    fn section_data(&self, index: usize) -> Result<&'a [u8], String> {
        self.elf
            .sections
            .get(index)
            .and_then(|section| self.elf.data(section))
            .ok_or_else(|| "invalid MIPS data section".into())
    }

    async fn vote_bases(&mut self, relocs: &[Reference]) -> Result<(), String> {
        let mut votes: HashMap<usize, HashMap<i64, usize>> = HashMap::new();
        let mut holds = HashMap::new();
        let target = self.target_at;
        for row in relocs {
            let Some(off) = row.section_off else { continue };
            if !matches!(row.kind, 5 | 6)
                || row.section == self.function_section
                || row.section >= 0xff00
            {
                continue;
            }
            if let Some((name, _)) = row.named.as_ref() {
                if self.resolve(name).await?.is_some() {
                    continue;
                }
            }
            for (_, &(kind, address)) in
                target.range(row.off as i64 - 0x200..=row.off as i64 + 0x200)
            {
                if kind != row.kind {
                    continue;
                }
                let base = wrapped(address - off);
                let key = (row.section, off);
                let cache_key = (key, base);
                let fits = if let Some(&fits) = holds.get(&cache_key) {
                    fits
                } else {
                    let fits = self.holds(key, wrapped(base + off)).await?;
                    holds.insert(cache_key, fits);
                    fits
                };
                if fits {
                    *votes
                        .entry(row.section)
                        .or_default()
                        .entry(base)
                        .or_default() += 1;
                }
            }
        }
        for (section, tally) in votes {
            let Some((&base, &count)) = tally.iter().max_by_key(|entry| entry.1) else {
                continue;
            };
            if count >= 2 && tally.values().filter(|&&other| other == count).count() == 1 {
                self.bases.insert(section, base);
            }
        }
        Ok(())
    }

    /// The candidate's instruction word at `off`, or None outside its code.
    fn word_at(&self, off: usize) -> Option<u32> {
        let start = off / 4 * 4;
        self.code.get(start..start + 4).map(|raw| self.elf.word(raw))
    }

    /// The ROM's instruction word at `off` in the function, or None outside it.
    fn target_word(&self, off: usize) -> Option<u32> {
        if off % 4 != 0 {
            return None;
        }
        let raw: [u8; 4] = self.target_code.get(off..off + 4)?.try_into().ok()?;
        Some(if self.target.big_endian { u32::from_be_bytes(raw) } else { u32::from_le_bytes(raw) })
    }

    /// (type, address) for a hi/lo pair the disassembler left as plain numbers (#312): a jump table that is an
    /// overlay's tail data has no symbol, so the target records no relocation for its `lui`/`lw`, but the ROM's words
    /// still hold the address. Only where the candidate has such a pair (rom/match.py's `_raw_ref`).
    fn raw_ref(&self, relocs: &[Reference], k: usize) -> Option<(u8, i64)> {
        let row = &relocs[k];
        if row.kind != 5 && row.kind != 6 {
            return None;
        }
        let mut same = relocs.iter().filter(|other| same_symbol(other, row));
        let mate = if row.kind == 5 {
            same.find(|other| other.off > row.off && other.kind == 6)
        } else {
            same.filter(|other| other.off < row.off && other.kind == 5).last()
        }?;
        let (hi_off, lo_off) = if row.kind == 5 { (row.off, mate.off) } else { (mate.off, row.off) };
        let (hi, lo) = (self.target_word(hi_off)?, self.target_word(lo_off)?);
        if hi >> 26 != LUI {
            return None;
        }
        Some((row.kind, wrapped((i64::from(hi & 0xffff) << 16) + i64::from(lo as u16 as i16))))
    }

    /// Whether the code adds an index to the datum's address before the load this `%lo` completes (#335): a
    /// switch's `lw $t,%lo(tbl)($at)` after `addu $at,$at,$idx` reads any entry, so its width says nothing about how
    /// much of the table must match. Anything the `lui` pair doesn't explain counts as indexed (rom/match.py).
    fn indexed(&self, relocs: &[Reference], k: usize) -> bool {
        let row = &relocs[k];
        let Some(word) = self.word_at(row.off) else { return true };
        let Some(hi) = relocs[..k].iter().rev().find(|other| other.kind == 5 && same_symbol(other, row)) else {
            return true;
        };
        let Some(lui) = self.word_at(hi.off) else { return true };
        let base = (word >> 21) & 0x1f;
        if lui >> 26 != LUI || (lui >> 16) & 0x1f != base {
            return true;
        }
        (hi.off / 4 + 1..row.off / 4).any(|i| self.word_at(i * 4).is_some_and(|w| adds(w, base)))
    }

    /// Whether a `$gp`-relative load reads an indexed entry (#335): its base isn't `$gp` itself.
    fn gp_indexed(&self, row: &Reference) -> bool {
        self.word_at(row.off).is_none_or(|word| (word >> 21) & 0x1f != 28)
    }

    /// match.section_place: the voted base, where the target refers to that address and the ROM there can hold
    /// the datum (a zero low word alone can vote a double onto zeros of .bss).
    async fn section_place(&mut self, key: Key, kind: u8) -> Result<Option<i64>, String> {
        let Some(base) = self.bases.get(&key.0) else {
            return Ok(None);
        };
        let address = wrapped(base + key.1);
        if !self.target_at.values().any(|&hit| hit == (kind, address)) {
            return Ok(None);
        }
        Ok(self.holds(key, address).await?.then_some(address))
    }

    fn place_data(&mut self, key: Key, address: i64, load: Option<Option<usize>>) {
        if !self.data.contains_key(&key) {
            self.data_order.push(key);
        }
        let data = self.data.entry(key).or_insert(Datum {
            address,
            width: Some(0),
        });
        if let Some(load) = load {
            data.width = data.width.zip(load).map(|(a, b)| a.max(b));
        }
    }

    async fn address(&mut self, relocs: &[Reference], k: usize, prefer_base: bool) -> Result<Option<i64>, String> {
        let row = &relocs[k];
        if row.kind == 8 {
            self.problem(if self.target.gp == 0 {
                "R_MIPS_LITERAL (8) needs the target $gp, which is not configured. Check actual target $gp use and compiler small-data settings (-G0 avoids generated $gp-relative literals); do not guess $gp or literal placement."
            } else {
                "R_MIPS_LITERAL (8) literal-pool linking is not supported here yet, even with a known target $gp. Do not guess literal placement."
            }.into());
            return Ok(None);
        }
        let Some(addend) = row.residual else {
            self.problem(format!(
                "relocation type {} is not supported here",
                row.kind
            ));
            return Ok(None);
        };
        if row.kind == 7 && self.target.gp == 0 {
            self.problem(
                "your code uses $gp-relative data, but this game doesn't: compile with -G0".into(),
            );
            return Ok(None);
        }
        if let Some(name) = &row.external {
            let mut base = self.resolve(name).await?;
            if base.is_none() && row.kind == 4 {
                if let Some(&(4, target)) = self.target_at.get(&(row.off as i64)) {
                    if self.reader.library_name(name).await? {
                        let candidate = wrapped(target - addend);
                        let previous = *self.library.entry(name.clone()).or_insert(candidate);
                        if previous == candidate {
                            base = Some(candidate);
                        } else {
                            self.problem(format!("`{name}` is called at two different ROM addresses (0x{previous:08X} and 0x{candidate:08X}); the game's code reaches them by their own names"));
                        }
                    }
                }
            }
            if base.is_none() {
                base = self.require_symbol(name).await?;
            }
            return Ok(base.map(|base| wrapped(base + addend)));
        }
        let off = row.section_off.ok_or("missing MIPS section offset")?;
        let key = (row.section, off);
        let named = row.named.clone();
        if row.section == self.function_section {
            if let Some((name, residual)) = named {
                if name == self.symbol_name {
                    return Ok(Some(self.target.vram + residual));
                }
                return Ok(self
                    .require_symbol(&name)
                    .await?
                    .map(|base| base + residual));
            }
            self.problem(format!(
                "a jump into .text+0x{off:X} that isn't part of {}",
                self.target.name
            ));
            return Ok(None);
        }
        let mut bound = None;
        if let Some((name, residual)) = &named {
            bound = self.resolve(name).await?.map(|base| base + residual);
        }
        let address = if let Some(address) = bound {
            if row.section_symbol || row.local {
                self.placements.entry(key).or_insert(address);
            }
            address
        } else {
            let mut want = self.target_at.get(&(row.off as i64)).copied();
            if prefer_base || want.is_none_or(|(kind, _)| kind != row.kind) {
                if let Some(placed) = self.section_place(key, row.kind).await?.filter(|&p| p != 0) {
                    want = Some((row.kind, placed));
                }
            }
            if want.is_none_or(|(kind, _)| kind != row.kind) {
                want = self.raw_ref(relocs, k);
            }
            let Some((_, mut address)) = want.filter(|&(kind, _)| kind == row.kind) else {
                let label = if let Some((name, residual)) = named {
                    format!("{name}+0x{residual:X}")
                } else {
                    format!("{}+0x{off:X}", self.section_name(row.section)?)
                };
                self.problem(format!(
                    "your code refers to {label} where the ROM's code has no address"
                ));
                return Ok(None);
            };
            // match.address: a `%hi` holds only the upper half, so the `%lo` places the datum. IDO loads a
            // double's halves the other way round after a sum, and the disassembler names the `lui` after the first.
            let previous = *self.placements.entry(key).or_insert(address);
            let same_half = (previous + 0x8000) >> 16 == (address + 0x8000) >> 16;
            if previous == address {
                if row.kind != 5 {
                    self.hi_placed.remove(&key);
                } else if !self.data.contains_key(&key) {
                    self.hi_placed.insert(key);
                }
            } else if same_half && row.kind == 5 {
                address = previous;
            } else if same_half && self.hi_placed.remove(&key) {
                self.placements.insert(key, address);
                if let Some(datum) = self.data.get_mut(&key) {
                    datum.address = address;
                }
            } else {
                self.problem(format!(
                    "{}+0x{off:X} is used for two different ROM addresses",
                    self.section_name(row.section)?
                ));
                return Ok(None);
            }
            self.unnamed.insert(key);
            address
        };
        let load = (row.kind != 5).then(|| {
            let start = row.off / 4 * 4;
            self.code
                .get(start..start + 4)
                .and_then(|raw| width(self.elf.word(raw) >> 26))
                // #335: an indexed load reads whichever entry runs, not the datum's first bytes
                .filter(|_| !(row.kind == 6 && self.indexed(relocs, k) || row.kind == 7 && self.gp_indexed(row)))
        });
        self.place_data(key, address, load);
        Ok(Some(address))
    }

    async fn run_core(&mut self, relocs: &[Reference], prefer_base: bool) -> Result<(Vec<u8>, Vec<DiffReloc>, bool), String> {
        self.vote_bases(relocs).await?;
        let mut linked = self.code[..self.code.len() / 4 * 4].to_vec();
        let mut canonical = Vec::with_capacity(relocs.len());
        for (k, row) in relocs.iter().enumerate() {
            if let Some(address) = self.address(relocs, k, prefer_base).await? {
                let start = row.off / 4 * 4;
                if let Some(raw) = linked.get_mut(start..start + 4) {
                    let word = patch(
                        self.elf.word(raw),
                        row.kind,
                        address as u32,
                        self.target.gp as u32,
                    )?;
                    let patched = if self.target.big_endian {
                        word.to_be_bytes()
                    } else {
                        word.to_le_bytes()
                    };
                    raw.copy_from_slice(&patched);
                }
                let (name, offset) = if (self.target.vram
                    ..self.target.vram + self.target_code.len() as i64)
                    .contains(&address)
                {
                    (self.target.name.clone(), address - self.target.vram)
                } else {
                    self.reader.name_at(address).await?
                };
                let value = match row.kind {
                    4 => (offset >> 2) & 0x03ff_ffff,
                    5 => ((offset + 0x8000) >> 16) & 0xffff,
                    6 => offset & 0xffff,
                    _ => wrapped(offset),
                };
                canonical.push(DiffReloc(row.off as i64, i64::from(row.kind), name, value));
            } else {
                let name = if row.symbol.is_empty() {
                    "local"
                } else {
                    &row.symbol
                };
                canonical.push(DiffReloc(row.off as i64, i64::from(row.kind), format!("?{name}"), 0));
            }
        }
        self.place_pointees().await?;
        let instructions_exact = linked == self.target_code;
        for key in self.data.keys().copied().collect::<Vec<_>>() {
            self.verify_data(key, instructions_exact).await?;
        }
        Ok((linked, canonical, instructions_exact))
    }

    async fn run(&mut self, relocs: &[Reference], prefer_base: bool) -> Result<Value, String> {
        let (linked, canonical, instructions_exact) = self.run_core(relocs, prefer_base).await?;
        let mut placements: BTreeMap<&str, BTreeMap<i64, i64>> = BTreeMap::new();
        for (&(section, off), &address) in &self.placements {
            placements
                .entry(self.section_name(section)?)
                .or_default()
                .insert(off, address);
        }
        let canonical_json: Vec<Value> = canonical
            .into_iter()
            .map(|DiffReloc(off, kind, name, value)| json!([off, kind, name, value]))
            .collect();
        Ok(json!({
            "code": hex(self.code), "relocs": canonical_json, "exact": instructions_exact && self.problems.is_empty(),
            "problems": self.problems, "placements": placements, "instructions_exact": instructions_exact,
            "linked": hex(&linked), "data_mismatches": self.mismatches, "required": self.required,
        }))
    }
}

pub async fn link<R: Reader>(request: &Value, reader: &mut R) -> Result<Value, String> {
    link_bytes(&bytes(&request["object"])?, &request["target"], reader).await
}

#[allow(clippy::too_many_arguments)]
async fn link_parsed_symbol<R: Reader>(
    object: &[u8],
    elf: &Elf<'_>,
    symtab: usize,
    symbols: &[Symbol<'_>],
    metadata: &crate::mips_ecoff::Procedures<'_>,
    prepared_target: &PreparedTarget,
    symbol_name: &str,
    reader: &mut R,
) -> Result<Option<LinkedBytes>, String> {
    let target = &prepared_target.target;
    let Some(prepared) = mips_elf::evidence_typed(elf, symtab, symbols, symbol_name, metadata) else {
        return Ok(None);
    };
    if target.big_endian != prepared.big_endian {
        return Err("the link produced no code".into());
    }
    let code = object
        .get(prepared.start..prepared.start + prepared.size)
        .ok_or("invalid ELF function")?;
    let mut first: Option<(LinkedBytes, usize)> = None;
    for prefer_base in [false, true] {
        let mut linker = Linker::new(
            elf,
            symbols,
            target,
            symbol_name,
            &prepared_target.target_code,
            &prepared_target.target_at,
            code,
            prepared.section,
            metadata,
            reader,
            false,
        );
        let (linked, canonical, instructions_exact) = linker.run_core(&prepared.relocs, prefer_base).await?;
        let problem_count = linker.problems.len();
        let exact = instructions_exact && problem_count == 0;
        let result = LinkedBytes {
            code: code.to_vec(),
            linked,
            relocs: canonical,
            exact,
            problems: linker.problems,
        };
        if let Some((initial, count)) = first.take() {
            return Ok(Some(if problem_count <= count { result } else { initial }));
        }
        if exact || linker.bases.is_empty() {
            return Ok(Some(result));
        }
        first = Some((result, problem_count));
    }
    unreachable!("the retry returns one of the two results")
}

pub(crate) async fn link_bytes_prepared<R: Reader>(
    object: &[u8],
    prepared_target: &PreparedTarget,
    reader: &mut R,
) -> Result<Option<LinkedBytes>, String> {
    link_bytes_prepared_symbol(object, prepared_target, None, reader).await
}

pub(crate) async fn link_bytes_prepared_symbol<R: Reader>(
    object: &[u8],
    prepared_target: &PreparedTarget,
    symbol_override: Option<&str>,
    reader: &mut R,
) -> Result<Option<LinkedBytes>, String> {
    let Some(elf) = Elf::read(object) else {
        return Ok(None);
    };
    if elf
        .sections
        .iter()
        .any(|section| section.flags & 0x802 == 0x802)
    {
        return Ok(None);
    }
    let Some(symtab) = elf.section(".symtab") else {
        return Ok(None);
    };
    let Some(symbols) = elf.symbols(symtab) else {
        return Ok(None);
    };
    let metadata = crate::mips_ecoff::functions(&elf, &symbols);
    let symbol_name = symbol_override.unwrap_or(&prepared_target.target.name);
    link_parsed_symbol(object, &elf, symtab, &symbols, &metadata, prepared_target, symbol_name, reader).await
}

/// Parse one multi-function MIPS ELF object once and link each requested symbol independently against `prepared_target`.
pub(crate) async fn link_bytes_prepared_batch<R: Reader>(
    object: &[u8],
    prepared_target: &PreparedTarget,
    symbol_names: &[&str],
    reader: &mut R,
) -> Result<Option<Vec<Option<LinkedBytes>>>, String> {
    let Some(elf) = Elf::read(object) else {
        return Ok(None);
    };
    if elf
        .sections
        .iter()
        .any(|section| section.flags & 0x802 == 0x802)
    {
        return Ok(None);
    }
    let Some(symtab) = elf.section(".symtab") else {
        return Ok(None);
    };
    let Some(symbols) = elf.symbols(symtab) else {
        return Ok(None);
    };
    let metadata = crate::mips_ecoff::functions(&elf, &symbols);
    let mut out = Vec::with_capacity(symbol_names.len());
    for &symbol_name in symbol_names {
        out.push(link_parsed_symbol(object, &elf, symtab, &symbols, &metadata, prepared_target, symbol_name, reader).await?);
    }
    Ok(Some(out))
}

pub(crate) async fn link_bytes<R: Reader>(
    object: &[u8],
    target: &Value,
    reader: &mut R,
) -> Result<Value, String> {
    let prepared_target = PreparedTarget::from_value(target)?;
    let target = &prepared_target.target;
    let Some(elf) = Elf::read(object) else {
        return Ok(Value::Null);
    };
    if elf
        .sections
        .iter()
        .any(|section| section.flags & 0x802 == 0x802)
    {
        // Allocated SHF_COMPRESSED sections need the compatibility reader.
        return Ok(Value::Null);
    }
    let Some(symtab) = elf.section(".symtab") else {
        return Ok(Value::Null);
    };
    let Some(symbols) = elf.symbols(symtab) else {
        return Ok(Value::Null);
    };
    let metadata = crate::mips_ecoff::functions(&elf, &symbols);
    let Some(prepared) = mips_elf::evidence_typed(&elf, symtab, &symbols, &target.name, &metadata) else {
        return Ok(Value::Null);
    };
    if target.big_endian != prepared.big_endian {
        return Ok(
            json!({"problems": ["the compiler produced code in the wrong byte order for this game"]}),
        );
    }
    let code = object
        .get(prepared.start..prepared.start + prepared.size)
        .ok_or("invalid ELF function")?;
    let mut first = None;
    for prefer_base in [false, true] {
        let mut linker = Linker::new(
            &elf,
            &symbols,
            target,
            &target.name,
            &prepared_target.target_code,
            &prepared_target.target_at,
            code,
            prepared.section,
            &metadata,
            reader,
            true,
        );
        let result = linker.run(&prepared.relocs, prefer_base).await?;
        let problems = linker.problems.len();
        if let Some((initial, count)) = first.take() {
            return Ok(if problems <= count { result } else { initial });
        }
        if result["exact"] == true || linker.bases.is_empty() {
            return Ok(result);
        }
        first = Some((result, problems));
    }
    unreachable!("the retry returns one of the two results")
}
