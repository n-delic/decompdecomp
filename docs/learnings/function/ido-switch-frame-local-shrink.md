---
title: IDO 7.1 switch frame shrink by eliminating redundant pointer locals and growing inner matrix array
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-16
---

## What the function looked like

`func_80300FF4` in `aero-fighters-assaul` (N64, 151 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

The saved best scored 5 (only 5 stack-frame rows differing: target `addiu $sp, $sp, -0x88` / `0x88` and `arg1`/`arg2` spills at `0x8c`/`0x90`, vs candidate `-0x98` / `0x98` and `0x9c`/`0xa0`; every instruction, register, and local spill offset inside the body matched).

The saved best had:
- a redundant `arg0_in` -> `arg0` parameter copy local,
- a single-assignment pointer-offset alias `void *sp34; sp34 = (arg0 + 0x1B4);`,
- a single-use vtable load `void *temp_v1 = *(s32 **)((s8 *)temp_v0 + 0xD8);` read only on the next statement,
- three non-overlapping `void *temp_*` pointer temporaries in `case 1` (`temp_v0`, `temp_a0_2`, `temp_v0_2`), plus a fenced `temp_v0_3` in `case 2`,
- an undersized 4x4 matrix array `s32 sp38[15];` inside `case 2`'s `if` block (`math_mtx4Identity` writes 16 floats).

## The source change and measured result

Hypothesis (unconfirmed in proprietary IDO source): under IDO 7.1 `-O2`, every declared scalar local reserves a 4-byte stack home slot even when kept in a register.

Applying the following reductions together in one combined step (judged with `fast_judge.py` and confirmed via app `compile_and_diff`):
1. Removed the redundant `arg0_in`/`arg0` parameter copy (`-4` bytes).
2. Inlined `sp34 = (arg0 + 0x1B4)` into its uses (`-4` bytes; IDO still CSEs and spills it to `0x34($sp)`).
3. Inlined `temp_v1` into the immediately following indirect call (`-4` bytes).
4. Merged `temp_a0_2` and `temp_v0_2` into `temp_v0` within `case 1` (`-8` bytes), leaving the fenced `temp_v0_3` in `case 2` separate.
5. Grew `s32 sp38[15];` to `s32 sp38[16];` (or `f32 sp38[16];`, `+4` bytes).

Net frame change: `-20 + 4 = -16` bytes (`-0x98` -> `-0x88`).
- Measured score: **5 -> 0** (byte-identical match, 151/151 instructions).
- Automated in `decomp-repair` as the Rust-only family `ido_frame_local_shrink` (PR RetroReversing/decomp-repair#3476); `decomprepair run ido_frame_local_shrink` on the saved best produces child 0 scoring **0**.

## Failed experiments

- Growing `s32 sp38[15]` -> `s32 sp38[16]` alone: score 5 -> 11 (`sp38` shifts to `0x34($sp)`, frame stays `0x98`).
- Hoisting `sp38[15]` or `f32 sp38[16]` to function scope: score 8 / 11 (`sp38` moves to `0x50`/`0x4c($sp)`).
- Removing `arg0_in`/`arg0` alone: score 5 -> 11 (frame `0x90`, `sp38` shifts to `0x34($sp)`).
- Removing `f32 temp` or `f32 staged_value`: score 95–114 (breaks FP register allocation around the `120.0f` add and `29.0f` compare).
- Merging `temp_v0_3` (in `case 2`) into `temp_v0` (in `case 1`) or inlining `temp_v0_3`: score 15 (3 register rows: `$a2`/`$v1` instead of `$v0` for `lw $v0, 0x134($s0)`).

## Controlled evidence vs single function

Single-function observation on `func_80300FF4` (`aero-fighters-assaul`, IDO 7.1 `-O2`), verified both by hand (`fast_judge.py` and app `compile_and_diff`: 5 -> 0) and via `decomprepair run ido_frame_local_shrink` (child 0: 5 -> 0).
