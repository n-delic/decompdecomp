---
title: kmc split update and arm disjoint float locals
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
families: spelled_update_assign_fold, float_local_merge, split_assign_compound_fold, self_assign_to_compound
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's steering smoothing (127 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It reads
the current value, clamps a scaled input through a matched callee, applies a dead zone (`x < -K`, `x > K`, else 0) or
an `|x|`-weighted curve, and then moves the current value toward `x` by at most 0.005 or halfway (`(x + cur) * 0.5f`),
negated by a global flag. The saved best was m2c's draft at 15: three register rows, the `|x|` `neg.s` reading the copy
instead of `x`, and the halfway sum computed straight into the output's saved register (`add.s $f20, $f20, $f4;
mul.s $f20, $f20, $f0`) where the target uses a scratch (`add.s $f2, $f4, $f20; mul.s $f20, $f2, $f0`).

The source change, and the measured result before and after (scores, the judge used):

The app's judge-worker (`fast_judge.py`), confirmed by `compile_and_diff` (0, byte-identical). From the saved best:
- A. the clamp result updated in place (m2c's `var_ft0 = x + K` written as `x += K`, `x *= a`): 15 -> 10.
- B. the output written into the old value's local (m2c's `var_fs0` written as `cur`): 795 alone, 10 with A.
- C. m2c's `v = x + cur; v = v * 0.5f;` as one expression `v = (x + cur) * 0.5f;`: 835 alone, 50 with A, 0 with A+B.
A plain rewrite (one `x` updated in place, `d = x - cur` after the clamp, `a = (x >= 0.0f) ? x : -x`, the output
written back into `cur`) is exact too; there, writing the output into its own local `out` gives 80 and the halfway sum
held in `d` gives 65.

C is decomp-repair's rule `spelled_update_assign_fold` (#4006): `split_assign_compound_fold` folds only the compound
form, and `self_assign_to_compound` reaches that form with no change in the code (10 -> 10), so a greedy chain never took
it. A and B are refused by `float_local_merge`, which pairs locals by textual order: the new local is first set in the
first arm of an `if/else if/else` chain while the old one is still read in a later arm, though in every path the old value
dies where the new one is set (repair list 1797895451-dfde).

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` on the saved best and on the A+B state: no child of 400 judged improved (15, 10).
- On the saved best, the abs as a ternary (380) or as `if (x >= 0) a = x; else a = -x;` (1437), and the sum held in
  the difference local alone (140): the abs shape only comes right once `x` is one variable.
- Collapsing m2c's `temp = load; temp_fs0 = temp;` copy and its `do { } while (0)` flag fence is not needed (neutral
  with the three edits, 810 alone).

What is controlled evidence and what is one function:

One function, judged exact. The three-edit table is a controlled subset grid on that function (every combination of
four candidate edits, then of the fold with the rest); the reason the split update keeps the sum in the output's register
is not isolated in the compiler's dumps (hypothesis: with two statements the first set of `v` is a separate insn that
global.c gives `v`'s own register).
