---
title: a test against an arm-picked constant belongs in each arm (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 164-instruction N64 function (KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g). Three arms of an if chain store a
phase and a float, then `if (n != 7/4/1) x *= 0.6f;`. The target has one compare, one `swc1` and one `mul` after the
join, and each arm ends `sw phase; j join; li $v0, K`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. A local `k = 7/4/1` compared once after the join scored 1195 (the `li` took `$v1` and was scheduled
ahead of the store). Writing `if (n != K) { x *= 0.6f; }` in each arm, with the phase store before the float store:
0; jump2 cross-jumps the copies back into one. Float store first: 795. Repair: decomp-repair rule
`chain_picked_constant_test_into_arms` (#5023).

Failed experiments that would otherwise be repeated:

Every order of the three statements in each arm with the local kept, and a `value` local for the float stored after
the join, stayed at 1055 or worse.

What is controlled evidence and what is one function:

One function.
