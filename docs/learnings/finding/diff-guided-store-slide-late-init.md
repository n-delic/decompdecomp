---
title: diff-guided store slide for late misplaced stores in long straight-line initializers
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## What the function looked like

`func_802C8628` in AeroFighters Assault (266 instructions, IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`): a straight-line initializer containing 96 independent float/int field stores to `arg0`. The saved best (score 220) was byte-identical except for a single misplaced zero-float store `swc1 $f0, 0x10fc($a0)` appearing right after `0x10f8` instead of right before `0x10b0`.

## Source change and measured result

Moving `(*(f32 *)((char *)(arg0) + 0x10FC)) = 0.0f;` three statements later (from before `0x101C` to between `0x1024` and `0x10B0`) took the exact judge score from `220` to `0` (byte-identical, rev `310bbc7b219d43c5b879`).

## Why existing permuter families missed it

`statement_slide` slides every statement in a straight-line run with a global cap of 120 variants (`LIMIT + FAR_LIMIT`). On a 96-statement run, that budget is exhausted on distance-1 slides across lines 0..95 and distance-2 slides up to line 51, never reaching a distance-3 slide on line 87 (`0x10FC`).

Implemented the Rust-only diff-guided family `diff_guided_store_slide` in `RetroReversing/decomp-repair` (PR #3635): it reads differing store offsets (`sb`/`sh`/`sw`/`sd`/`swc1`/`sdc1`/`swl`/`swr`, excluding `$sp` spills) from `rows` and slides only the statements writing those offsets up to ±8 positions past independent neighbours.

## Failed experiments that would otherwise be repeated

- Moving `0x10FC = 0.0f` to distance ±1 or ±2 around its original spot (scores 220–240) or after `0x10B0` (295) did not improve the score; the target position was strictly between `0x1024` and `0x10B0` (distance +3).
- `float_zero_local` (`f32 zero = 0.0f`) regressed to 665.

## Scope of evidence

One function (`func_802C8628`) for the exact 220 -> 0 match; the `statement_slide` 120-variant cap exhaustion is structural for any straight-line run longer than ~60 statements.
