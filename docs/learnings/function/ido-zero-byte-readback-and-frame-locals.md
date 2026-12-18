---
title: ido zero byte readback and frame locals
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## Function and compiler

- Project: `aero-fighters-assaul` (N64), `func_802FBF74` (200 instructions).
- Compiler and flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (m2c draft with a `do { ... } while (0);` fence) scored 167: frame `-0x60` vs target `-0x38`, missing `andi $v0, $zero, 0xff` (`addiu $v1, $v0, -1; addiu $a2, $v0, 1`), and two separate `addiu ..., $zero, 1` loads (`u16 *` vs `s16 *`).

## Source change and measured results

Measured with the app's exact judge (`fast_judge.py` and `compile_and_diff` via `setup.py try`):

1. **Read back the just-stored `u8` zero field** instead of m2c's `temp_v0 = 0 & 0xFF; temp_v1 = temp_v0 - 1; temp_a2 = temp_v0 + 1;`:
   - Writing `arg0->unkA4 = 0; arg0->unkA6 = arg0->unkA4 - 1; arg0->unkA8 = arg0->unkA4; arg0->unkAA = arg0->unkA4 + 1;` (and using `arg0->unkA4` for `0xAC..0xB0` as well) causes IDO 7.1 `-O2` to emit `andi $v0, $zero, 0xff; addiu $v1, $v0, -1; addiu $a2, $v0, 1` (hypothesis, unconfirmed in proprietary IDO source: copy propagation forwards the stored `0` through the `u8` load's zero-extension mask rather than constant-folding `0 & 0xFF`).
2. **Unify halfword constant-1 store signedness**: changing `M2C_FIELD(arg0, u16 *, 4) = 1;` and `6` to `s16 *` (matching `0x160`/`0x162`) lets IDO share one `addiu $a3, $zero, 1` register.
3. **Eliminate redundant m2c scalar locals** to shrink the IDO `-O2` frame from `-0x60` to `-0x38`: inline the six single-use call-result locals (`temp_v0_2`..`temp_v0_7`) into their `M2C_FIELD` stores and next-statement calls, and collapse `temp_a0` / `temp_a0_2` into the single `f32 *sp30` pointer local (or `f32 *mtx;`).

- Starting `best.c`: score **167**.
- Struct rewrite using separate `unkA4`/`unkA5` read-backs and mixed `u16`/`s16`: score **664** (frame `-0x38` matched, `andi` appeared twice, `addiu 1` appeared twice).
- Unified `s16` and single `unkA4` read-back without `f32 *mtx`: score **14** (only 14 stack-offset rows: spill at `0x34($sp)` instead of `0x30($sp)`).
- Adding single `f32 *mtx` local (or mechanical `best_mech.c` keeping `M2C_FIELD` and `f32 *sp30`): score **0 (byte-identical)**.
- Automated in Rust-only `decomp-repair` family `ido_zero_byte_readback_frame` (`RetroReversing/decomp-repair#3609`): `decomprepair run ido_zero_byte_readback_frame best.c --function func_802FBF74` reaches **167 -> 0** in one step.

## Failed experiments

- Keeping `temp_v0 = 0 & 0xFF;` or `(u8)0` casts: IDO `-O2` constant-folds these to `$zero`, never emitting `andi $v0, $zero, 0xff`.
- Reading both `arg0->unkA4` (for `0xA6..0xAA`) and `arg0->unkA5` (for `0xAC..0xB0`): emits two `andi ..., $zero, 0xff` and two pairs of `addiu ±1` (score 664).
- Omitting the single `f32 *mtx` / `sp30` local leaves the CSE spill at `0x34($sp)` instead of `0x30($sp)` (score 14).

## Scope of evidence

- Single-function observation on `func_802FBF74` in `aero-fighters-assaul` under IDO 7.1 `-O2`. The mechanical rewrite is verified end-to-end against the exact judge via `ido_zero_byte_readback_frame`.
