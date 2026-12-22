---
title: A float zero the target keeps in $fs0 across a call is a local set before the guard ahead of it (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's car-against-car push (303 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's
own profile). Two flags (`inZ`, `inX`) from bounds tests, `if (inZ & inX) { separateObjects(...); return; }`, a matrix call,
then two clamp blocks: `if (inZ) { force[2] = 0.0f; } else { force[2] = local[2] * 2000.0f; if (p[2] > 0.0f) {...} else if
(p[2] < 0.0f) {...} }` and the same for `inX`. The target has `mtc1 $zero, $fs0` just before the `and` of the two flags,
`swc1 $fs0, 0x18($sp)` in the `inZ` arm and `c.lt.s $fs0, ...` in its compares, while the `inX` block uses a fresh
`mtc1 $zero, $ft0` and `sw $zero` for its store. The callers' matched C gave the prototype: six parameters, the last an
unused `f32`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge-worker (`fast_judge.py`) and the app's `compile_and_diff`:
- m2c's draft: 3750. A typed rewrite (a `Car` record, the callers' prototype, nested `if` clamps for m2c's
  `var_condition_bit` gotos, the shared tail once, `*=` and read-backs): 510, every row but the zero.
- `f32 zero;` declared, `zero = 0.0f;` on the line before `if (inZ & inX)`, and `force[2] = zero;` in the `inZ` arm: 0.
  The compares written `p[2] > zero` / `p[2] < zero` as well: also 0; the compares alone with the store a literal: also 0.
- From the draft in m2c's own spelling the edits are: literal `1` for m2c's `var_s0 = 1` compare (3665), the
  condition-bit gotos as nested ifs (2645), the zero local (2135); from there the library finishes alone
  (`chain_arm_check_goto` 1210, `frame_slot_read_back` 555, 75, `merge_disjoint_temporaries` 0).

Failed experiments that would otherwise be repeated:

- `f32 zero = 0.0f;` at its declaration: 1320. Set after the second matrix call (just before the arm): 215. Set one
  statement earlier (before `inZ = 0;` or before the first subtraction): 160.
- The zero also used in the `inX` block (store and compares): 410.
- Reusing the float locals that later hold `avg` (which the target also keeps in `$fs0`) or `scale` for the zero: 280, 273.
- The declaration's place among the locals changes nothing.

What is controlled evidence and what is one function:

One function. The placement results are controlled (one statement moved, everything else equal). Hypothesis, not checked
in the compiler's source: a literal `0.0f` store is `sw $zero` and a literal gets no register across a call, so only a user
variable live across the `jal` lands in a callee-saved FPR; set earlier, its longer live range changes the allocation of
the bounds tests. decomp-repair rule `saved_float_zero_arm_store` (#4438, #4447) writes the step from the typed source
(510 -> 0) and from m2c's spelling (2645 -> 2135). Repair request 1797955983-792b: `m2c_value_temporaries_readback`
inlines the two paths' `var_fv0`/`var_condition_bit` into the label's `if` and drops the `-4000.0f` path (an unfaithful
child the greedy chain takes).
