---
title: IDO 7.1 -O2 parallel-walker strided do-while loop and duplicate vtable load temps
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

## Symptom & Target

`aero-fighters-assaul` `func_802FD728` (polished name `initTrackPaths`, 325 instructions), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The function initializes three `0x6A0`-byte elements of an array at `arg0 + 0x414` (`+0x414`, `+0xAB4`, `+0x1154`) and then loops over the three elements (`for (i = 0; i < 3; i++)`) making two vtable calls (reading `vtbl` at `+0x5B4` relative to `arg0`) and six helper calls per element.

m2c emitted the strength-reduced loop with three parallel stepped locals (`var_s3 = 0`, `var_s2 = arg0`, `var_s1 = arg0 + 0x414`, stepped by `0x6A0` with `var_s2 += 848; var_s2 += 848;` until `var_s3 != 0x13E0`) and two separate vtable temporaries (`temp_s0_4`, `temp_s0_5`) for the two consecutive loads of `M2C_FIELD(var_s2, ..., 0x5B4)`. That extra register pressure in uopt shifted the earlier `arg0 + 0x414` temporary from `$s0` into `$s3` and reordered the prologue saves (`sw $s3, 0x34($sp)` instead of `sw $s0, 0x28($sp)`).

## Controlled Ablation (exact judge: `fast_judge.py`)

Starting from the saved best (`score 375`):

| Variant | Score | Notes |
| --- | ---: | --- |
| Saved best (m2c parallel walkers + separate `temp_s0_4`/`temp_s0_5`) | 375 | 27 regalloc, 4 operand, 1 different |
| Inline `temp_s0`/`temp_s0_2`/`temp_s0_3` only | 375 | No change |
| Merge `temp_s0_5 -> temp_s0_4` only | 607 | Worse alone |
| Merge `temp_s0_5 -> temp_s0_4` + combine `var_s2 += 848; var_s2 += 848;` -> `+= 0x6A0` | 547 | Worse alone |
| Fold parallel-walker `do-while` into `for (var_s3 = 0; var_s3 < 3; var_s3++)` only | 348 | Slight improvement, still regalloc mismatch |
| **Fold parallel-walker `do-while` into `for` + merge `temp_s0_5 -> temp_s0_4`** | **0** | **Byte-identical** |

## Automation

Implemented as Rust-only `decomp-repair` family `parallel_walker_strided_for_loop` (PR RetroReversing/decomp-repair#3753). Running `decomprepair propose --only parallel_walker_strided_for_loop` on the saved best emits the combined child (`000_parallel_walker_strided_for_loop.c`) in 3.3 ms, which scores **0** (byte-identical) under the exact judge.

## Failed Experiments

- Declaration reordering (`var_s1`/`var_s2`/`var_s3` vs `temp_s0*`): unchanged (375 / 405).
- Explicit `u8 *var_s4 = arg0;` copy: unchanged (405).
- Fixing only `var_s2 += 848; var_s2 += 848;` to `var_s2 += 0x6A0;` without folding the walkers into a `for` loop: 410 (worse).
- Merging `temp_s0_5 -> temp_s0_4` without folding the parallel walkers: 607 (worse).

## Scope of Evidence

Controlled single-function ablation on `aero-fighters-assaul` `func_802FD728` / `initTrackPaths`; the combined rewrite is general to any m2c strength-reduced parallel-walker `do { ... } while (counter != LIMIT);` loop with disjoint duplicate `M2C_FIELD` load temporaries.
