---
title: IDO -O2 unrolled nested zeroing loops and forwarded 8-byte struct copies
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
---

## What the function looked like

`func_80203930` (renamed `initAudioEventCallbacks` after match; 94 instructions, N64, `aero-fighters-assaul`) had a saved best of `485` under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. Its 4 nearest deciding matched neighbours were built with `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.

The target assembly had three parts:
1. A 4x-unrolled nested zeroing loop over a 30-element table (`0x24`-byte slots: `entries[4]` of 8-byte `{fn, ctx}` plus `s32 count`).
2. A 5-element loop (`0x54`-byte lists: `entries[10]` plus `s32 count`) whose inner 10-iteration loop was unrolled 4x with a 2-iteration prologue (`j = 2`, `j += 4`, `j != 10`) and `count = 0` inside the inner loop.
3. Three callback registrations setting an 8-byte global `gCallbackEntry{A,B,C}` (`fn = func_...; ctx = 0;`) and copying it by value into `gAudioEventCallbackTable[k].entries[count]`, where IDO forwarded `fn` directly into word 0 while reloading word 1 from `&gCallbackEntry{A,B,C} + 4` (`lw`/`sw`).

## Source change and measured results

Measured with the app's exact judge (`fast_judge.py` and `compiler_experiments` / `suggest`):

- Saved best (`m2c` unrolled pointer-walk loops + split 2-word stores):
  - `ido-7.1 -O2`: **485**
  - `ido-5.3 -O2`: **485**
- Plain C with nested struct-array `for` loops + split field stores (`.fn = func; .ctx = gCallbackEntryX.ctx;`):
  - `ido-7.1 -O2`: **3635** (IDO folds the reloaded `0` and recomputes `&table[k].entries[count]` twice)
  - `ido-5.3 -O2`: **3635**
- Plain C with nested struct-array `for` loops + by-value 8-byte struct assignment (`table[k].entries[table[k].count] = gCallbackEntryX;`):
  - `ido-7.1 -O2`: **55** (11 register rows in the registration tail)
  - `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: **0 (byte-identical)**

## Permuter family

Added Rust-only family `ido_forwarded_struct_copy` in `RetroReversing/decomp-repair` PR #3797. Running `decomprepair run ido_forwarded_struct_copy` on the split-store form reproduces **3635 -> 55** under `ido-7.1 -O2` and **3635 -> 0** under `ido-5.3 -O2`.

## What is controlled evidence and what is one function

Single-function observation on `func_80203930` (`initAudioEventCallbacks`), with a controlled ablation isolating the forwarded 8-byte struct copy (`3635 -> 55` under `ido-7.1`, `3635 -> 0` under `ido-5.3`) from the compiler switch (`485 -> 485` on the old saved best).
