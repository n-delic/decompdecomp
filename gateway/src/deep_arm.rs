//! The ARM and Thumb half of the native deep judge (deep_judge.rs): a candidate object's function is linked at the original's
//! address (`arch/arm.py`'s `link`) and scored instruction by instruction (`scoring._diff`, with this gateway's own `scoring`).
//!
//! Only misses are answered here. A function that links to the original's very bytes is declined, so the app's judge, which also
//! checks the data the candidate defines and what it calls, is the only one that can ever call it a match. That is why none of
//! `arm.link`'s problem texts or its data verification is ported: neither changes the linked bytes, and the score reads only those.

use std::collections::HashMap;

use capstone::prelude::*;
use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::deep_judge::{Linked, Linker, Plan};
use crate::{mips_elf, rom_project, scoring};

const EM_ARM: u32 = 40;
const R_ARM_PC24: u8 = 1;
const R_ARM_ABS32: u8 = 2;
const R_ARM_THM_CALL: u8 = 10;
const R_ARM_CALL: u8 = 28;
const R_ARM_JUMP24: u8 = 29;
const REL: u32 = 9;
const RELA: u32 = 4;
const STT_SECTION: u8 = 3;

/// Destination of a Thumb `bl` pair at `code[at..at + 4]` located at address `pc` (`arm.thumb_bl_dest`).
fn thumb_bl_dest(code: &[u8], at: usize, pc: i64) -> Option<i64> {
    let field = code.get(at..at + 4)?;
    let first = u16::from_le_bytes([field[0], field[1]]);
    let second = u16::from_le_bytes([field[2], field[3]]);
    if first & 0xF800 != 0xF000 || second & 0xE800 != 0xE800 {
        return None;
    }
    let mut high = i64::from(first & 0x7FF);
    if high & 0x400 != 0 {
        high -= 0x800;
    }
    Some((pc + 4 + (high << 12) + (i64::from(second & 0x7FF) << 1)) & 0xFFFF_FFFF)
}

/// Destination of an ARM `b`/`bl` word at `code[at..at + 4]` located at address `pc` (`arm.arm_b_dest`).
fn arm_b_dest(code: &[u8], at: usize, pc: i64) -> Option<i64> {
    let word = u32::from_le_bytes(code.get(at..at + 4)?.try_into().ok()?);
    if (word >> 25) & 7 != 5 {
        return None;
    }
    let mut immediate = i64::from(word & 0xFF_FFFF);
    if immediate & 0x80_0000 != 0 {
        immediate -= 0x100_0000;
    }
    Some((pc + 8 + (immediate << 2)) & 0xFFFF_FFFF)
}

/// The function's bytes with each relocated field that names what the original refers to replaced by the original's bytes.
pub fn link(object: &[u8], name: &str, original: &[u8], vram: i64, resolve: &dyn Fn(&str) -> Option<i64>) -> Result<Vec<u8>, String> {
    let elf = mips_elf::Elf::read_machine(object, EM_ARM).filter(|elf| !elf.big_endian).ok_or("not a little-endian ARM object")?;
    let table = elf.section(".symtab").ok_or("the object has no symbol table")?;
    let symbols = elf.symbols(table).ok_or("the object's symbols cannot be read")?;
    // (STT_FUNC with a size, as agbcc and GNU as mark them; the last one of a name wins, as in the app's reader)
    let function = symbols
        .iter()
        .rev()
        .find(|symbol| symbol.name == name && symbol.kind == 2 && symbol.size > 0 && symbol.section > 0 && symbol.section < 0xFF00)
        .ok_or("the object has no sized function of that name")?;
    let section = usize::from(function.section);
    let start = (function.value & !1) as usize; // Thumb functions have the low bit set
    let bytes = elf.sections.get(section).and_then(|header| elf.data(header)).ok_or("the function's section cannot be read")?;
    let mut code = bytes.get(start..bytes.len().min(start + function.size as usize)).ok_or("the function is outside its section")?.to_vec();
    for header in elf.sections.iter().filter(|header| header.info == section && matches!(header.kind, REL | RELA)) {
        let stride = if header.kind == RELA { 12 } else { 8 };
        if header.stride != stride || header.size % stride != 0 {
            return Err("unexpected relocation entries".into());
        }
        let names = elf.symbols(header.link).ok_or("a relocation's symbols cannot be read")?;
        for entry in elf.data(header).ok_or("relocations cannot be read")?.chunks_exact(stride) {
            let Some(at) = (elf.word(&entry[..4]) as usize).checked_sub(start).filter(|at| *at < code.len()) else { continue };
            let info = elf.word(&entry[4..8]);
            let kind = info as u8;
            if !matches!(kind, R_ARM_PC24 | R_ARM_ABS32 | R_ARM_THM_CALL | R_ARM_CALL | R_ARM_JUMP24) {
                continue; // (R_ARM_V4BX patches nothing; an unsupported type is left as the object has it)
            }
            if at + 4 > original.len() {
                continue; // longer than the original: left as it is
            }
            if at + 4 > code.len() {
                return Err("a relocation runs past the function".into());
            }
            let symbol = names.get((info >> 8) as usize).ok_or("a relocation names no symbol")?;
            let symbol_name = if symbol.kind == STT_SECTION {
                elf.section_name(usize::from(symbol.section)).ok_or("a section symbol cannot be named")?
            } else {
                symbol.name
            };
            let pc = vram + at as i64;
            let copy = match kind {
                // a pointer: only one to a name nobody knows stays unfilled
                R_ARM_ABS32 => (symbol.section > 0 && symbol.section < 0xFF00) || resolve(symbol_name).is_some(),
                _ => {
                    let destination = if kind == R_ARM_THM_CALL { thumb_bl_dest(original, at, pc) } else { arm_b_dest(original, at, pc) };
                    matches!((resolve(symbol_name), destination), (Some(base), Some(to)) if to & !1 == base & !1)
                }
            };
            if copy {
                code[at..at + 4].copy_from_slice(&original[at..at + 4]);
            }
        }
    }
    Ok(code)
}

fn disassemble(code: &[u8], thumb: bool) -> Result<Vec<Value>, String> {
    let mode = if thumb { arch::arm::ArchMode::Thumb } else { arch::arm::ArchMode::Arm };
    let mut decoder = Capstone::new().arm().mode(mode).endian(capstone::Endian::Little).detail(false).build().map_err(|error| error.to_string())?;
    decoder.set_skipdata(true).map_err(|error| error.to_string())?;
    let decoded = decoder.disasm_all(code, 0).map_err(|error| error.to_string())?;
    // `scoring._disassemble` with no relocations (both sides are linked code). Its rewrite of numeric jump targets never applies:
    // capstone writes ARM's as `#0x1c`.
    decoded
        .iter()
        .map(|instruction| {
            let at = instruction.address() as usize;
            let mnemonic = instruction.mnemonic().unwrap_or("");
            let operands = instruction.op_str().unwrap_or("");
            let encoding = code.get(at..at + instruction.bytes().len()).ok_or("an instruction runs past the code")?;
            Ok(serde_json::json!({"offset": at, "mnemonic": mnemonic, "operands": operands,
                                  "text": format!("{mnemonic} {operands}").trim(),
                                  "encoding_hex": crate::mips_rom::hex(encoding)}))
        })
        .collect()
}

/// The link-and-score step of an ARM plan: Err means "Python judges this one".
pub fn linker(plan: &Plan) -> Result<Linker, String> {
    let thumb = plan.target["thumb"].as_bool().ok_or("the judge plan's target has no mode")?;
    let name = plan.target["name"].as_str().ok_or("the judge plan's target has no name")?.to_string();
    let vram = plan.target["vram"].as_i64().ok_or("the judge plan's target has no address")?;
    let original = decode_hex(plan.target["code"].as_str().ok_or("the judge plan's target has no code")?)?;
    let names: HashMap<String, i64> =
        serde_json::from_value(plan.project_inputs["names"].clone()).map_err(|error| format!("the judge plan has no symbol names: {error}"))?;
    let align = plan.align_branches;
    let target = disassemble(&original, thumb)?;
    Ok(Box::new(move |object: &[u8]| {
        let resolve = |symbol: &str| names.get(symbol).copied().or_else(|| rom_project::automatic_address(symbol));
        let code = link(object, &name, &original, vram, &resolve)?;
        if code == original {
            return Err("the original's bytes: only the app's judge says whether it matches".into());
        }
        let request = serde_json::json!({"arch": if thumb { "thumb" } else { "arm" }, "target_name": name, "candidate_name": name,
                                         "target": target, "candidate": disassemble(&code, thumb)?, "bytes_match": false,
                                         "align_branches": align, "details": true});
        let result = scoring::diff_value(request)?;
        let score = result["score"].as_i64().ok_or("the comparison produced no score")?;
        let rows = result["rows"]
            .as_array()
            .map(|rows| rows.iter().filter_map(|row| Some([row[0].as_str()?.to_string(), row[1].as_str()?.to_string(), row[2].as_str()?.to_string()])).collect())
            .unwrap_or_default();
        let output = format!("rs1:{}", crate::mips_rom::hex(&Sha256::digest(format!("{}\n[]", crate::mips_rom::hex(&code)).as_bytes())));
        Ok(Linked { exact: false, score, output, rows, problems: vec![] })
    }))
}

fn decode_hex(text: &str) -> Result<Vec<u8>, String> {
    if text.len() % 2 != 0 || !text.is_ascii() {
        return Err("the judge plan's code is not hex".into());
    }
    (0..text.len()).step_by(2).map(|at| u8::from_str_radix(&text[at..at + 2], 16).map_err(|error| error.to_string())).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_branch_destinations() {
        assert_eq!(thumb_bl_dest(&[0x00, 0xF0, 0x02, 0xF8], 0, 0x0800_0000), Some(0x0800_0008));
        assert_eq!(thumb_bl_dest(&[0xFF, 0xF7, 0xFE, 0xFF], 0, 0x0800_0000), Some(0x0800_0000));
        assert_eq!(thumb_bl_dest(&[0x70, 0x47, 0x70, 0x47], 0, 0), None);
        assert_eq!(arm_b_dest(&0xEAFF_FFFEu32.to_le_bytes(), 0, 0x100), Some(0x100));
        assert_eq!(arm_b_dest(&0xE12F_FF1Eu32.to_le_bytes(), 0, 0x100), None);
    }

    #[test]
    fn disassembles_thumb_as_the_app_does() {
        let rows = disassemble(&[0x10, 0xB5, 0x00, 0xE0, 0x70, 0x47], true).unwrap();
        assert_eq!(rows[0]["text"], "push {r4, lr}");
        assert_eq!(rows[1]["text"], "b #6");
        assert_eq!(rows[2]["text"], "bx lr");
    }
}
