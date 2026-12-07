---
title: box overlap bounds hoisted before tests
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
families: float_compare_bound_locals
---

What the function (or case) looked like and the exact compiler and flags:

A 140-instruction loop over an 8-entry table of debris objects (an N64 overlay): for the first free one whose box
overlaps the player's box on all three axes, it sets two flags, stores the new height and returns it. The test is
`!(bmax < amin) & !(amax < bmin)` per axis, three nested `if`s; the target computes all twelve bounds (four
`cx -/+ r`, four `ex -/+ 25.6f`, `cz - 102.4f`, `cz + 25.6f`, `ez + 38.4f`) before the first `c.lt.s`, each one beside
the load that feeds it. Built with `-O2 -g`, like its ten nearest matched neighbours (the project profile has no `-g`).

The source change, and the measured result before and after (scores, the judge used):

- A clean rewrite of m2c's draft, bounds written inside the tests: 4945 under the function's old `-O2` profile, 2425
  under `-O2 -g` (the app's `compiler_experiments` trial made `-O2 -g` the function's profile).
- Every bound in a local of its own, all set just before the first test: 1560.
- Each bound set right after the statement giving its last input a value, the subtraction of a pair before its
  addition, and the existing `top = cz + 25.6f;` moved up beside `cz - 102.4f`: 0 (fast_judge, then the app's exact
  trial and `suggest`).
- Order matters: the same placement with the addition first scored 2432; with `top` left where it was, 440 or 2812.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` from the inline-bounds source stops at 2032 (`address_taken_local`,
`arithmetic_operand_order`): `temporary_hoist` offers single hoists, each worse alone. The decomp-repair family
`float_compare_bound_locals` emits the whole set as one child (after inputs, subtraction first), plus the two other
orders.

What is controlled evidence and what is one function:

Verified on one function; the family's child from the inline-bounds source is the exact source. Whether other
compilers' box tests want the same order is not tested.
