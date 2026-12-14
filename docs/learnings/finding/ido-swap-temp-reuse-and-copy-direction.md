---
title: Reusing a copied local as a 3-statement swap temporary shifts IDO 7.1 float allocation
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
families: [swap_temp_copy_direction]
date: 2026-12-14
---

## Symptom

A 44-instruction approximate 3D distance helper (`max(|x|, |y|, |z|) + 0.25f * (other two)`) compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` stalled at score 35 with 7 register-only rows:

- The target computes `|arg2|` into `$f0` (`lwc1 $f0, 8($sp); neg.s $f0, $f0` / `mov.s $f0, $f4`), copies `$f0` to `$f14` (`mov.s $f14, $f0`), and uses `$f16` (the dead zero register) as the temporary for swapping the first two axes.
- The saved best assigned `|arg2|` to `var_fa1`, copied `var_fa1` into `var_fv0_3` (`var_fv0_3 = ((0, var_fa1)) * ((0, 1.0f));`), and then reused `var_fa1` as the 3-statement swap temporary (`var_fa1 = var_fv1; var_fv1 = var_fa0; var_fa0 = var_fa1;`). Reusing `var_fa1` both clobbered `var_fa1` across the swap and swapped the roles of `$f0` and `$f14`.

## Fix and measured results

Two coupled edits on the saved best (`fast_judge.py` and app `compile_and_diff`, same `ido-7.1 -O2` flags):

1. Reverse the copy direction between `var_fa1` and `var_fv0_3` across the `if (arg2 > 0.0f) ... else ...` block and the following copy: assign `var_fv0_3` in both branches, then `var_fa1 = ((0, var_fv0_3)) * ((0, 1.0f));`.
2. Split the 3-statement swap temporary out of `var_fa1` into a dedicated `f32 tmp;` local (`tmp = var_fv1; var_fv1 = var_fa0; var_fa0 = tmp;`).

Measured scores on the saved best (baseline **35**):
- Swap-temp split alone: **35** (neutral)
- Copy-direction reversal alone: **10** (35 -> 10)
- Combined (`swap_temp_copy_direction` in `decomp-repair` PR #3270): **0** (byte-identical match, verified in app `compile_and_diff` and via `decomprepair propose --only swap_temp_copy_direction`).

## Failed experiments

- Clean ternary or `if`/`else` rewrites without the inherited identity-scale scaffolding (`* 1.0f` / `* 0.0f`): **565**.
- Fixing the swap temp with a plain ternary for `arg2` instead of the `if`/`else` + identity copy: **355**.
- In-place parameter overwrites (`arg0 = ...`): **2780–3360**.

## Scope

One function (`aero-fighters-assaul` `func_802D054C`), verified with both `fast_judge.py` and the app judge; the Rust-only `swap_temp_copy_direction` family reproduces 35 -> 0 directly from the saved best.
