---
title: IDO 7.1 out-param matrix promotion, multi-write spill/temp elimination, and void return regalloc
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## Function and Compiler

`func_802BD30C` (160 instructions) in `aero-fighters-assaul`, compiled with N64 `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (`best.c`, score 13) matched every instruction and register, differing only in 13 stack-offset rows: frame `-0x50`/`+0x50` vs target `-0x70`/`+0x70`, and `&sp30` at `0x4c($sp)` vs target `0x30($sp)`. `sp30` was declared as a 4-byte `f32 sp30;` passed to `math_mtx4Identity(&sp30)` (which writes a 4x4 float matrix, `0x40` bytes), alongside `s32 __repair_unused_frame_0;` and 7 m2c temporaries/spill locals (`sp24`, `temp_v0`, `temp_v1`, `temp_v0_2`, `temp_a0`, `temp_a0_2`, `temp_a0_3`).

## Source Change and Measured Results

All scores measured with `fast_judge.py` (exact app judge) and confirmed with `compile_and_diff` (`setup.py try`):

1. Baseline `best.c`: **13** (13 stack diffs: `-0x50`, `sp30` at `0x4c`, `sp24` at `0x24`).
2. Promote `f32 sp30;` -> `f32 sp30[16];` and strip `s32 __repair_unused_frame_0;`: **13** (frame grows to `-0x88`, `sp30` at `0x48` — `0x18` bytes too large because IDO reserves 4-byte stack home slots for the 6 declared `temp_*` locals even when they live in registers).
3. Eliminate `temp_v0` (via `if (((*(s32 *)((s8 *)arg0 + 4)) = func_8021BA90()) == 0xFFFF)`), `temp_v1`, and `temp_a0`/`temp_a0_2`/`temp_a0_3`: **13** (frame `-0x78`, `sp30` at `0x38` — 8 bytes too large from remaining `sp24` + `temp_v0_2`).
4. Eliminate `sp24` (inlining `arg0 + 0x1A4`, `arg0 + 0x364`, `arg0 + 0x4F8`, `arg0 + 0x68C` so IDO CSE spills them automatically to `0x24($sp)`) and `temp_v0_2`: **60** (0 stack diffs: frame `-0x70`, `sp30` at `0x30`, spill at `0x24` all match 100%; 12 regalloc diffs `$v1/$a2` vs `$v0/$v1` on the three `arg0 + 0x27C` vtable calls).
5. Change extern return prototypes of `func_8021B838`, `func_8021ACB0`, `func_80231A24` from `s32` to `void` (so `$v0` is not treated as live/clobbered across `func_8021B838`), OR preserve the `do { ... } while (0);` wrapper around the first vtable call: **0** (byte-identical, 160 instructions, zero scaffolding in the `void`-prototype version).

Extended `decomp-repair` family `ido_outparam_array_promote` (PR `RetroReversing/decomp-repair#2942`) to also inline straight-line multi-write `ident + CONST` spill locals, `tmp = rhs; STORE = tmp; if (tmp <op> ...)` idioms, and single-def `do { tmp = rhs; } while (0);` locals; its child 0 closes `func_802BD30C` `best.c` **13 -> 0** in a single step.

## Failed Experiments

- Adding `register` to the 6 `temp_*` locals (`cand4.c`): **13** (unchanged `-0x88` / `0x48` — IDO still allocates stack home slots for `register`-qualified locals).
- Keeping `void *temp_v0_2;` alone without `sp24` (`cand8.c`): **28** (frame `-0x78` due to 8-byte stack alignment; spill shifted to `0x28($sp)`).
- Changing `M2C_VTableEntry::fn` return type to `s32` (`cand11.c`), indexing vtable via `(arg0 + 0x1A4) + 0xD8` (`cand12.c`), or using raw function-pointer cast without `do {} while (0)` (`cand14.c`): all **60** (identical instructions to step 4).

## Scope of Evidence

- One-function observation on `func_802BD30C` (`aero-fighters-assaul`), confirmed by controlled step-by-step diffs and reproduced automatically by `ido_outparam_array_promote` child 0 (13 -> 0) with `cargo test --release` passing the full unit test suite and golden corpus.
