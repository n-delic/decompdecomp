---
title: a float accumulator m2c stepped one operation a statement is the source's one Horner expression (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like and the exact compiler and flags: a 134-instruction Cody-Waite tangent in an N64 racing
game, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. A modf-like helper `f32 h(f32, f32 *)` reduces the argument twice
(`h(x * 2/pi, &xn)` rounded by hand, then `f = h(x, &y)`), `f = ((y - xn * C1) + f) - xn * C2`, a small-`f` shortcut,
then two interleaved Horner polynomials in `g = f * f` and `xden / -xnum` or `xnum / xden` by the parity of `(s32) xn`.
The saved best (225) and its plain form (260) differed only in 13 float register rows inside the polynomials: the target
ties each sum to the product (`mul.s $f2, ...; mtc1 $at, $f6; add.s $f2, $f2, $f6`), ours tied it to the loaded
coefficient (`add.s $f6, $f2, $f6`), so the numerator ran one register round from `$f2`.

The source change, and the measured result (app's judge, `fast_judge.py` and `compile_and_diff`):
- m2c wrote the numerator as a local stepped six statements (`v = (g * P3) + P2; v = v * g; v = v + P1; v = v * g;
  v = v * f; v = v + f;`). Written as one expression, `v = ((((g * P3) + P2) * g + P1) * g) * f + f;`, the plain form
  went 260 -> 0 with no other edit. The stepped local is one pseudo set six times; the one expression gives each
  intermediate a fresh pseudo that the add ties to its first operand (hypothesis from the rows, not read in local-alloc.c).
- The target stores `g` into the second reduction's address-taken out-variable (`swc1 $f4, 0x14($sp)` late in the
  block): the original reused it, `y = f * f;`, and read `y` in the polynomials. The saved best pinned that store early
  with `do { sp14 = temp; } while (0);` (225); with the fence the one-expression edit gives only 195. A plain `y = f * f`
  (or m2c's unfenced copy) lets the scheduler sink the store to where the target has it.
- decomp-repair rule `float_step_chain_expression` (PR #4128) folds 2-7 step chains into one expression; its child from
  the plain form judges 0.

Failed experiments that would otherwise be repeated: (earlier agents) reordering statements and operands around the
polynomial sum, hoisting the second call into a temporary, swapping the final add's operands: all 260. `prove_chain.py
--families all` from the plain form: 225 (`local_weight_ladder`) and nothing below in 400 judged children; decomprepair
0.6.1125 proposed 131 children and none touched the chain.

What is controlled evidence and what is one function: one function; the 260 -> 0 single edit is controlled (one
statement chain changed, everything else identical).
