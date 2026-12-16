---
title: IDO 7.1 non-adjacent same-width scalar declaration swap preserves intervening spill offsets
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-16
families: [scalar_slot_swap]
---

## Symptom

On an N64 `ido-7.1` function (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, `aero-fighters-assaul/func_802893CC`, 180 instructions), the saved best scored 2 with only 2 stack-offset rows differing (`swc1 $f6, 0x50($sp)` / `lwc1 $f0, 0x50($sp)` vs target `0x44($sp)` for `f32 sp44`):

```c
s32 spDC;        // 0xDC($sp)
char sp98[0x44]; // 0x98..0xDB($sp)
f64 sp58[8];     // 0x58..0x97($sp)
f32 temp_fa0;    // 0x54($sp) (unspilled)
f32 sp44;        // 0x50($sp) — target expects 0x44($sp)
f32 temp_fa1;    // 0x4C($sp) — matches target
f32 temp_fv1;    // 0x48($sp) — matches target
s32 temp_v0_2;   // 0x44($sp) (unspilled)
s32 temp_v0;     // 0x40($sp) (unspilled)
void *temp_s1_3; // 0x3C($sp) (unspilled)
```

Hypothesis (unconfirmed in IDO source, which is proprietary): IDO 7.1 `-O2` allocates 4-byte stack home slots to top-level scalar locals top-down in declaration order even when a scalar stays in a register. Moving `f32 sp44;` below `temp_fv1` by insertion shifts `temp_fa1` up to `0x50($sp)` and `temp_fv1` up to `0x4C($sp)`, regressing both already-matching spills (score `2 -> 6`).

## Source change and measured result

Swap `f32 sp44;` in place with a later same-width unspilled scalar (`s32 temp_v0;` or `s32 temp_v0_2;`):

```c
f32 temp_fa0;    // 0x54($sp)
s32 temp_v0;     // 0x50($sp) (unspilled, holds the slot)
f32 temp_fa1;    // 0x4C($sp) — unchanged, matches target
f32 temp_fv1;    // 0x48($sp) — unchanged, matches target
f32 sp44;        // 0x44($sp) — matches target
```

- Judge: `fast_judge.py` and live app `compile_and_diff` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- Score: `2 -> 0` (byte-identical, 180 instructions) in one step.
- Automated in `decomp-repair` as the Rust-only family `scalar_slot_swap` (RetroReversing/decomp-repair#3474): emits 22 proposals on `func_802893CC`, reaching score `0` at proposal index 4.

## Failed experiments that would otherwise be repeated

- Moving `f32 sp44;` after `temp_fa1`/`temp_fv1` by insertion: shifts `temp_fa1` and `temp_fv1` up by 4 bytes (score `2 -> 6`).
- Adding an extra `f32` local after `sp44`: shifts `temp_fa1`/`temp_fv1` down (score `2 -> 6`).
- `ido_sp_declaration_order` (3 proposals): fills the 16-byte gap between `sp58` and `sp44` using non-`spXX` locals in their original order (`temp_fa0, temp_fa1, temp_fv1, temp_v0_2`), placing `temp_fa1` at `0x50` and `temp_fv1` at `0x4C`.
- `declaration_front` (9 proposals) and `priority_tie_declaration_order` (8 proposals): neither exchanges cross-type non-adjacent scalars in place.

## Scope of evidence

Observed and verified on one 180-instruction IDO 7.1 function (`aero-fighters-assaul/func_802893CC`). The underlying mechanism (same-width in-place declaration swap preserving intervening top-down home slots) generalizes to any top-down scalar slot mismatch across `ido-7.1` and `ido-5.3`.
