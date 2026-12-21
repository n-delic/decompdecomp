---
title: ido float mul two int and matrix frame
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` `func_802BCC34` (134 instructions, N64), built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score `419`) had five stack matrices (`sp138`..`sp38`), two spilled call results (`sp30`, `sp34`), and a float multiply `updateTargetLink(...) * 2.0f`.
- Target emitted `lui $at, 0x4000; mtc1 $at, $ft1; mul.s $ft2, $fv0, $ft1` for `* 2`, whereas `best.c` (`* 2.0f`) strength-reduced to `add.s $f6, $f0, $f0`.
- Target frame was `0x178` with five `0x40`-byte matrices at `0x138`, `0xF8`, `0xB8`, `0x78`, `0x38`, plus `sp34` at `0x34` and `sp30` at `0x30`. `best.c` had truncated `sp138[15]`/`spF8[0x38]` plus extra scalar locals (`arg0_in`/`arg0`, `temp_v0`, `temp_a1`) that shifted `spF8..sp38` up by 8 bytes.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

1. `updateTargetLink(...) * 2.0f` -> `updateTargetLink(...) * 2`: `419 -> 14` (emits `lui $at, 0x4000; mtc1; mul.s` instead of `add.s`; added as Rust-only `decomp-repair` family `ido_float_mul_two_int`).
2. Restore all five `0x40`-byte matrices (`f32[4][4]`), drop redundant `arg0_in`/`arg0`, `temp_v0`, `temp_a1` scalar locals, and declare `f32 sp34;` before `s32 sp30;`: `14 -> 15` (all stack offsets and `0x178` frame match; 3 register rows left).
3. Change `M2C_UNK func_802B7B80(void *, s32, s32);` -> `void func_802B7B80(void *, s32, s32);`: `15 -> 5` (frees `$v0` after the call so the next load uses `$v0` instead of `$v1`).
4. Swap pointer-offset addition `off + obj` -> `obj + off` in the virtual-call `this` adjustment: `5 -> 0` (fixes `addu $a0, $v0, $t7` -> `addu $a0, $t7, $v0`).

Failed experiments that would otherwise be repeated:

- `2.0f * x` (`419`, still strength-reduced to `add.s`).
- `x / 0.5f` (`376`, emits `div.s` with `0x3f000000`, not `mul.s`).
- `x * 2.0` (`614`, promotes to `double` with `cvt.d.s`/`add.d`).
- Keeping `temp_v0` or `temp_a1` as block-scoped or `register` locals (`26` / `43`, IDO still reserves a stack home slot and grows the frame from `0x178` to `0x180`).
- Dropping the `do { sp30 = func_802E6DAC(...); } while (0);` wrapper (`427`, reorders `sw $v0, 0x30($sp)` ahead of `lw $a0, 4($s0)`).

What is controlled evidence and what is one function:

- Single-function observation on `aero-fighters-assaul/func_802BCC34`.
- Hypothesis (no IDO compiler source): IDO `-O2` strength-reduces `f32 * 2.0f` to `add.s`, but does not fold `f32 * 2` (integer literal `2` promoted to `f32`), leaving `lui 0x4000; mtc1; mul.s`. Because m2c always decompiles `mul.s` by `0x40000000` as `* 2.0f`, `ido_float_mul_two_int` generalizes to any IDO `-O2` function with this pattern.
