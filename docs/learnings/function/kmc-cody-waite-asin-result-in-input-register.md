---
title: a Cody-Waite asin/acos kernel whose result goes back into its input variable (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like and the exact compiler and flags: a 147-instruction N64 arcsine/arccosine kernel,
`f32 f(f32 x, s32 flag)`, the two wrappers calling it with `flag` 0 and 1. It is Cody and Waite's algorithm: `y = |x|`;
below 2.3e-10 nothing, at 1 or above `y = pi/2`, above 0.5 `i = 1 - flag; g = ((0.5f - y) + 0.5f) / 2; y = -(sqrt(g) +
sqrt(g))`, else `g = y * y`; then `y += y * P(g) / Q(g)` (P and Q of degree 4 and 5 as Horner chains); the result is
`(a[i] + y) + a[i]` (negated for x < 0) for asin and `(b[i] + y) + b[i]` or `(a[i] - y) + a[i]` for acos, with two
two-float tables. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`.

The source change, and the measured result before and after (the app's judge):
- m2c's draft (2225): `extern M2C_UNK` tables (each read gets a `cvt.s.w`), its inline `sqrtf` with the NaN retry written
  out (`v = sqrtf(g); if (v != v) v = sqrtf(g);`: the compiler's own expansion of one `sqrtf`), and the result in a
  local of its own.
- Clean rewrite: `extern f32 T[];`, one `sqrtf(g)`, `y = -(y + y)`, the result in `r`: 135.
- The result written back into `y` (`y = (a[i] + y) + a[i]; ... return y;`): 15. With two variables each arm's sum
  goes to a scratch register and the result to `$f0` (`add.s $f0, $f0, $f2`); the target keeps it in `y`'s `$f6` and
  ends `mov.s $f0, $f6`. m2c had named the two `var_ft1` and `var_ft1_2`: one register, one variable.
- `g = (0.5f - y) + 0.5f; g /= 2.0f;` in place of one expression: 0 (the sum goes straight into `g`'s `$f20`).

Library: from the saved best, `prove_chain --families all --max-judged 0` with the pinned 0.6.716 stalled at 15
(sqrtf_nan_fallback, frame_copy_local_fold, compound_operand_split, global_scalar_type x2); float_local_merge merges the
result into `var_fs0` (25), never into the input its own assignment reads. decomp-repair rule
`float_result_register_sibling_merge` (#4284) writes `var_X_2` as `var_X` when the function returns `var_X`; with it the
chain reaches 0 by itself (2225 -> 1625 -> 745 -> 315 -> 115 -> 15 -> 0).

Failed experiments that would otherwise be repeated: the default chain's 400-variant cap stops at 115; uncapped it
stops at 15 because compound_operand_split splits one acos arm (`r = a - y; r += a;`) as a stand-in for the merge.

What is controlled evidence and what is one function: one function; each step's score is the app's judge.
