---
title: IDO 5.3 struct-wrapped float array arg staging across multiple call sites
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-21
---

## Function and compiler

- **Function:** `func_802D89F8` (`initPlayerVehicle`), 112 instructions, N64 (`aero-fighters-assaul`).
- **Compiler / flags:** `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (project default was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`; per-function profile applied via `compiler_experiments` + `suggest`).
- **Pattern:** An `if`/`else` where each arm copies a 7-float table from rodata into a stack local (`Tbl7 sp44; Tbl7 sp28;`) and passes `sp44.w[sTuningIndex]` / `sp28.w[sTuningIndex]` as the third argument to `playMusicTrack(s32, s32, f32)` (passed in `$a2` under MIPS O32 because the first parameter is an integer/pointer).

## Source change and measured scores

Measured with `fast_judge.py` (exact app judge) on `func_802D89F8` (`initPlayerVehicle`):

1. **Baseline (`best.c`):** `ido-7.1` = 405, `ido-5.3` = 330 (two extra `trunc.w.s` because `playMusicTrack`'s 3rd parameter was typed `s32`, plus `s32 pad[2];` scaffolding).
2. **`plain.c` (`pad[2]` stripped):** `ido-7.1` = 414, `ido-5.3` = 339.
3. **Combined `float_indexed_arg_stage` (retype `playMusicTrack`'s 3rd param `s32 -> f32` + stage both `sp44.w[sTuningIndex]` and `sp28.w[sTuningIndex]` into one shared `f32` local):**
   - `ido-7.1` = **162**, `ido-5.3` = **2** (only the two `addiu $sp, 0x4c/0x30` vs `0x44/0x28` stack offsets remained).
   - Staging only one of the two call sites while retyping the prototype regressed to `ido-7.1` = 617–622, `ido-5.3` = 462 (the unstaged call site folded into `lw $a2` instead of `lwc1 $f0; mfc1 $a2, $f0`).
4. **`ido_sp_declaration_order` (move `void *temp_v0; void *temp_v0_2;` before `sp44`/`sp28`, keeping the `f32` staging local after `sp28`):**
   - `ido-7.1` = **160**, `ido-5.3` = **0** (exact byte-identical match, zero scaffolding).

## Failed experiments

- Retyping `playMusicTrack`'s 3rd param to `f32` without staging the indexed read into an `f32` local: `ido-5.3` = 920 (folds `lwc1` + `mfc1` into `lw $a2`).
- Keeping `s32 pad[2];` alongside the new `f32` staging local: `ido-5.3` = 11 (frame grows from `0x68` to `0x70`).
- Staging only one of the two `playMusicTrack` call sites: `ido-5.3` = 462.

## Repair family

Extended `float_indexed_arg_stage` in `RetroReversing/decomp-repair` (PR #3769) to:
1. Recognize struct-wrapped float arrays (`typedef struct { f32 field[N]; } T; ... var.field[idx]`), and
2. Emit a combined child that stages all matching call sites of `(callee, arg_idx)` into one shared `f32` local when multiple sites exist.

Controlled evidence: `plain.c` -> `float_indexed_arg_stage` -> `ido_sp_declaration_order` reproduces `414 -> 162 -> 160` under `ido-7.1` and `339 -> 2 -> 0` under `ido-5.3` on `func_802D89F8` (`initPlayerVehicle`).
