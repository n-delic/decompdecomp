---
title: IDO 7.1 if-body post-increment materializes slt into $v0 instead of $at
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
families: [if_body_postincrement]
---

## Symptom and compiler

On a 67-instruction N64 stream-search function compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, the saved best (score 10) matched every instruction except two register rows on a guarded counter increment:

- Target: `slt $v0, $s0, $s2; beqz $v0, .L_exit; addiu $s0, $s0, 0x1`
- Candidate (`if (var_s0 < arg4) { var_s0 += 1; ... }`): `slt $at, $s0, $s2; beqz $at, .L_exit; addiu $s0, $s0, 0x1`

Hypothesis (not confirmed in IDO source): a plain `if (x < bound) { x += 1; ... }` lowers the branch through `as1`'s `bge` macro (which uses `$at`), whereas `if (x++ < bound) { ... }` requires evaluating `x < bound` before incrementing `x`, so `uopt`/`ugen` materializes `slt $v0, $s0, $s2` into a real register (`$v0`) and schedules `addiu $s0, $s0, 1` in the `beqz $v0` delay slot (when `x` is dead on the false path).

## Source change and measured result

Judged with the app's exact MIPS judge (`fast_judge.py` and `compile_and_diff` via MCP):

1. Baseline saved best: **score 10** (`if (var_s0 < arg4) { var_s0 += 1; ... }`).
2. Fold the leading increment into the `if` condition (`if (var_s0++ < arg4) { ... }`): **score 10 -> 2** (eliminated both `$at` vs `$v0` rows; left only 2 stack-offset rows `0x38($sp)` vs `0x3c($sp)` because the post-increment added a 4-byte compiler temporary).
3. Drop the redundant copy local `var_v1` (using `var_v0` directly): **score 2 -> 0** (restored the 4-byte frame slot offset for `sp3C` from `0x38($sp)` to `0x3c($sp)`). Fixing the 1-arg `void` prototype of the callee also scored **0**.

## Failed experiments that would otherwise be repeated

- Rewriting the comparison (`arg4 > var_s0`, `!(var_s0 >= arg4)`, `(var_s0 < arg4) != 0`, `&& 1`): unchanged at **10**.
- Materializing the comparison into a local (`var_v0 = var_s0 < arg4; if (var_v0 != 0)`): worse (**25**).
- Rewriting the loop as `while ((var_v0 = ...) != 0)` with `if (var_s0 >= arg4) break;` or `if (var_s0++ >= arg4) break;`: worse (**19** and **300**).
- Reordering declarations or inlining `sp3C` without dropping `var_v1`: stayed at **2** or **4**.

## Evidence level

Single-function observation verified to exact score 0 in the app's judge. Implemented as the Rust-only `if_body_postincrement` family in `decomp-repair` (PR #2934), verified to emit the exact 10 -> 2 child on the baseline source.
