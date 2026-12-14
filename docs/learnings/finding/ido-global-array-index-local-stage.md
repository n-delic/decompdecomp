---
title: IDO 7.1: staging a global byte array index into an existing dead s32 local puts lbu in $v0 and base in $v1
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
families: [global_array_index_local_stage]
---

## Symptom

In `aero-fighters-assaul` `func_8028E210` (104 insns, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), two global float tables (`D_80323614`, `D_8032363C`) are indexed by a global `u8` (`D_8032AA80`) across both arms of an `if (D_8032AA80 == 0x10)` branch.

In the target assembly, `&D_8032AA80` stays in `$v1`, and every table read reloads `lbu $v0, ($v1)` into `$v0` followed by `sll $t7/$t8/$t9/$t0, $v0, 2` into a fresh temporary register:

```asm
lbu  $v0, ($v1)
sll  $t7, $v0, 2
addu $at, $at, $t7
lwc1 $f8, %lo(D_80323614)($at)
```

In the saved best (score 50, 10 regalloc diffs), `D_80323614`/`D_8032363C` were declared `extern M2C_UNK` and indexed with byte-offset casts `*(f32 *)((u8 *)&D_80323614 + (D_8032AA80 * 4))`, plus a block-local `int temp = D_8032AA80 * 4;` on the first read. That gave `$v0` to `temp` (pushing `&D_8032AA80` to `$v1`), but shifted in place (`sll $v0, $v0, 2`) on the first read and allocated `$t7`/`$t9`/`$t1` for the remaining `lbu` loads.

## Fix

1. Retype the scaled global symbols to typed arrays (`extern f32 D_80323614[]; extern f32 D_8032363C[];`) and drop the block-local `int temp`.
2. Stage `D_8032AA80` into the existing dead top-level `s32` local (`temp_v0`, otherwise first written later by `temp_v0 = func_8021BA90();`) immediately before each array lookup:

```c
temp_v0 = D_8032AA80;
M2C_FIELD(arg0, f32 *, 0xD4) = D_80323614[temp_v0];
temp_v0 = D_8032AA80;
M2C_FIELD(arg0, f32 *, 0xD8) = D_8032363C[temp_v0];
```

Hypothesis (not confirmed in IDO source): assigning the global `u8` to an existing `s32` local gives that local `$v0` across all four reloads, pushes the CSE'd `&D_8032AA80` address to `$v1`, and keeps the typed-array `IXA` shift in fresh temporaries `$t7`/`$t8`/`$t9`/`$t0`.

## Measured results (`fast_judge.py` and app `compile_and_diff`)

- Saved best (`int temp = D_8032AA80 * 4` + byte-offset casts, `ido-7.1 -O2`): **50** (10 regalloc diffs)
- Typed `extern f32[]` arrays alone (`D_80323614[D_8032AA80]`, `ido-7.1 -O2`): **75** (15 regalloc diffs; `&D_8032AA80` moves to `$v0`, each `lbu` takes `$t7/$t9/$t1/$t3`)
- Typed `extern f32[]` arrays alone under `ido-5.3 -O2`: **75** (same 15 regalloc diffs)
- Typed `extern f32[]` arrays + staging `temp_v0 = D_8032AA80;` before each read (`ido-7.1 -O2`): **0** (byte-identical, 104 insns)

## Automation

Added Rust-only `decomp-repair` family `global_array_index_local_stage` (retypes scaled byte-offset global array reads and stages the global index into a dead top-level scalar integer local).

## Scope

Single-function measurement on `aero-fighters-assaul` `func_8028E210` (`ido-7.1 -O2`).
