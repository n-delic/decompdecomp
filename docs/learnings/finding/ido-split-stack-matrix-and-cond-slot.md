---
title: IDO split 4x4 stack matrix and scalar condition slot
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## What the function looked like

`func_802C35B8` (99 instructions, `aero-fighters-assaul`, N64 IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

The saved best (score 1) matched every instruction in the body except one stack-offset row: the target put `spA0` at `0xA0`, `sp98` at `0x98`, `sp90` at `0x90`, left `0x88..0x8F` unused, and placed `sp7C[3]` at `0x7C..0x87`, `sp4C` at `0x4C`, `sp48` at `0x48`, and `sp3C[3]` at `0x3C`. The saved best had `spA0` at `0x88` because:

1. m2c split a 64-byte (`0x40`) 4x4 float matrix `Mtx sp4C` (`f32[4][4]`) whose fourth row's `x, y, z` elements were saved/restored around `math_mtx4Identity` into `char sp4C[0x30]` plus `f32 sp7C[3]`, losing the 4 bytes of `sp4C[3][3]` (`0x88..0x8B`).
2. IDO 7.1 allocates stack locals highest-offset first in declaration order and reserves a 4-byte stack slot for each declared `s32` local even when its value stays in a register. The original declared `s32 n;` between `sp90` and `sp4C` (filling `0x8C..0x8F`) to hold the return value of `func_802AD4E8`, matching sibling `func_802C4624`.
3. Two scaffolding locals (`int record_index; int unused_choice;`) at the top of the saved best accidentally occupied `0xA0..0xA7`, pushing `sp98`/`sp90` to their target slots while forcing `spA0` down into the `0x88` hole.

## Source change and measured result

- Starting from `plain.c` (score 5, scaffolding stripped), merged `char sp4C[0x30]` + `f32 sp7C[3]` into `f32 sp4C[4][4]`, rewrote `sp7C[k]` to `sp4C[3][k]`, sorted `spXX` declarations highest-offset first (`spA0`, `sp98`, `sp90`, `sp4C`, `sp3C`), and staged `if (func_802AD4E8(...) > 0)` through `s32 __repair_cond_ret;` declared right above `sp4C`.
- Measured with `fast_judge.py` and confirmed with `compile_and_diff` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):
  - Saved best: score 1 -> matched clean candidate (`Mtx sp4C` + `s32 n`): **score 0** (byte-identical).
  - `plain.c`: score 5 -> `ido_stack_matrix_merge` proposal #2: **score 0** (byte-identical).
- Implemented as Rust-only `decomp-repair` family `ido_stack_matrix_merge` (RetroReversing/decomp-repair#2866).

## Failed experiments

- Merging `sp4C[0x30]` + `sp7C[3]` into `f32 sp4C[4][4]` and sorting `spXX` without removing `record_index`/`unused_choice` and without the 4-byte scalar `n` between `sp90` and `sp4C`: score 24 (all stack offsets shifted down by 4–8 bytes).
- Earlier sessions tried padding arrays (`spA0[0x10]`, `f64 sp88`, `char pad88[8]`) and declaration-order tweaks without merging the split matrix (all 5–24).

## Scope of evidence

One function (`func_802C35B8`) controlled on `plain.c` (5 -> 0) and saved best (1 -> 0), corroborated by matched sibling `func_802C4624` in the same file using the exact same `spA0`, `sp98`, `sp90`, `n`, `Mtx sp4C`, `void *sp48`, `f32 sp3C[3]` declaration layout.
