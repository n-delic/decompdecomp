---
title: IDO 5.3 float division by integer 2 preserves div.s and CSEs sibling 2 argument
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- Project / function: `aero-fighters-assaul` (N64), `func_802C1CE4` (193 instructions, saved best score 711 under default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- Target assembly copies two 24-byte `Blk` structs using `$at`/`$t0` (the IDO 5.3 struct-copy regalloc signature, vs `$t9`/`$t8` under IDO 7.1), divides `*(f32 *)(arg0 + 0xE0)` by `2.0f` using `div.s $f6, $f4, $f0` (with `$f0 = 2.0f` loaded via `lui $at, 0x4000; mtc1 $at, $f0`), and reuses `$f0` as the 6th call argument (`swc1 $f0, 0x14($sp)`) in `spawnEffectDobj`.
- Actual compiler: `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.

The source change, and the measured result before and after (scores, the judge used):

1. Clean faithful rewrite (`f32 spF0[16]; s32 temp_v0; s32 spD4[6]; Blk spBC; Blk spA4;`, `f32 arg1, f32 arg2`, direct float literals `0.05f`/`0.4f`, dropping uninitialized `fs3` and extra `f2` local):
   - Under `ido-7.1-ncc -O2`: **711 -> 419 -> 214 -> 200** (exact instructions/frame/stack/floats, but 40 integer regalloc diffs because IDO 7.1 allocates `$t9/$t8` instead of `$at/$t0` in struct copies).
   - Under `ido-5.3 -O2`: **866** (every integer register, struct copy, and stack offset exact, but `*(f32 *)(arg0 + 0xE0) / 2.0f` was folded by `cfe` to `* 0.5f`, rotating all subsequent float temporaries).
2. Rewriting `/ 2.0f` to integer `/ 2`:
   - `ido-5.3 -O2` (`fast_judge.py`): **866 -> 336** (`div.s` restored, but `2` and `2.0f` in argument 6 were not CSE'd, leaving an extra `mtc1 $at, $f10`).
3. Also rewriting the sibling 6th call argument `2.0f` to integer `2` (`spawnEffectDobj(..., *(f32 *)(arg0 + 0xE0) / 2, 1.0f, 1.0f, 2, ...)`):
   - `ido-5.3 -O2` (`fast_judge.py` and app `suggest` exact judge): **336 -> 0 (byte-identical)**!
- Landed as JSON repair rule `ido_float_div_two_int` in `RetroReversing/decomp-repair#3900` (verified `866 -> 0` on `func_802C1CE4`).

Failed experiments that would otherwise be repeated:

- Wrapping the float literal in a comma expression (`*(f32 *)(arg0 + 0xE0) / (0, 2.0f)`): still folded to `* 0.5f` under `ido-5.3 -O2` (score **866**, unchanged).
- Staging `r0 = 2.0f; ... / r0, ..., r0`: `uopt` propagated `2.0f` and folded to `* 0.5f` (score **866**, unchanged).
- Staying on `ido-7.1-ncc -O2` (with `-g3`, `-mips1`, `-signed`, or without `-Wab,-r4300_mul`): never produces `$at/$t0` in the struct copy (best **200**).

What is controlled evidence and what is one function:

- Controlled on `func_802C1CE4` under `ido-5.3 -O2`: single-step `/ 2.0f -> / 2` (`866 -> 336`) and joint sibling `2.0f -> 2` (`336 -> 0`), verified byte-identical by both `fast_judge.py` and the app's `suggest` judge.
- Single function observation; the JSON rule `ido_float_div_two_int` generalizes the `/ 2.0f -> / 2` and sibling `2.0f -> 2` rewrite for any MIPS function whose target assembly contains `div.s`.
