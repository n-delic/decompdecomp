---
title: Aero Fighters Assault func_802C4200 — split 4x4 stack matrix merge and IDO stack layout (12 -> 0)
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
families:
  - ido_stack_matrix_merge
---

## What the function looked like and the exact compiler and flags

- Project: `aero-fighters-assaul` (N64), function `func_802C4200` (163 instructions).
- Compiler and flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (no per-function profile change).
- The saved best (score 12) came from m2c + Deep Permuter with a split 4x4 float matrix (`char sp4C[0x28]` shrunk from `0x30`, plus `f32 sp7C[3]` for row 3's `x, y, z` saved/restored around `math_mtx4Identity`), three separate `f32 sp3C/sp40/sp44` locals, a leading `struct { s32 fA0; } __repair_frame;` with `phantom_wide`, `arg0_in`/`arg0` copy, and `temp_v0`/`temp_v0_2`/`temp` temporaries.
- Matched neighbour `func_802C35B8` (61% similar) showed the true IDO top-down stack layout for this family of weapon/projectile functions:
  `s32 spA0[2]; f32 sp98[2]; f32 sp90[2]; s32 n; Mtx sp4C; void *sp48; f32 sp3C[3];`
  where `Mtx` is `f32[4][4]` (64 bytes, `0x4C..0x8B`), `sp4C[3][0..2]` sits at `0x7C..0x84`, `s32 n` fills the 4-byte slot at `0x8C`, `void *sp48` sits at `0x48`, and `f32 sp3C[3]` sits at `0x3C..0x47`.

## The source change, and the measured result before and after

- Replacing the split `char sp4C[0x28]` + `f32 sp7C[3]` and `__repair_frame`/`phantom_wide`/`temp_v0`/`temp` scaffolding with the true stack declarations (`s32 spA0[2]; f32 sp98[2]; f32 sp90[2]; s32 n; Mtx sp4C; void *sp48; f32 sp3C[3];`) and assigning `func_802AB448(...)` directly to `sp48`:
  - First isolated `fast_judge.py` probe (`cand1.c`, with `func_802AB448` 3rd param typed `s32` and passed `0`): **score 400** (only 2 instructions differed: target `addiu $a2, $zero, 0` vs `move $a2, $zero`).
  - Changing `func_802AB448`'s 3rd parameter back to `f32` and passing `0.0f` (`cand2.c`, submitted via `setup.py try` / `compile_and_diff`): **12 -> 0** (byte-identical, 163 instructions, zero scaffolding).

## Failed experiments that would otherwise be repeated

- Previous Haiku sessions tried adding dummy padding arrays (`padZ[1]`, `padZ[2]`, `sp7C[4]`, `sp7C[5]`, `s32 sp88[2]`) between `sp7C[3]` and `sp90[2]` on top of the `__repair_frame` saved best, scoring 13–29 because the 8-byte gap at `0x88..0x8F` is actually `sp4C[3][3]` (4 bytes) plus `s32 n` (4 bytes), not a standalone gap.
- Typing `func_802AB448`'s 3rd argument (`0.0f` in `$a2`) as `s32` emitted `move $a2, $zero` instead of IDO's `addiu $a2, $zero, 0` for a float `0.0f` passed in an integer argument register.

## Permuter gap fixed

- `ido_stack_matrix_merge` in `decomp-repair` already existed for this pattern (written for `func_802C35B8`), but failed to fire on `func_802C4200`'s saved best for two reasons:
  1. Its leading-declaration scanner stopped at multi-line `struct { ... } __repair_frame;`, returning 0 declarations.
  2. It required `0x30..0x40` bytes for the base buffer, missing `char sp4C[0x28]` after earlier frame-shrink passes.
- Both gaps were fixed in `RetroReversing/decomp-repair#2940` (`ido_stack_matrix_merge`).

## What is controlled evidence and what is one function

- Controlled: the `s32` vs `f32` 3rd argument on `func_802AB448` isolated solely the two `addiu $a2, $zero, 0` vs `move $a2, $zero` instructions (400 -> 0).
- One function: the full stack-layout cleanup (12 -> 0) on `func_802C4200`, corroborating twin `func_802C35B8`.
