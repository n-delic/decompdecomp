---
title: A negated ternary test changes the likely branch of an inline absolute value (KMC GCC 2.7.2)
kind: finding
compiler: KMC GCC 2.7.2
evidence: verified
date: 2026-12-22
---

What the function looked like and the exact compiler and flags: an 81-instruction N64 leaf that returns the index of
the largest of three absolute values, each comparison evaluating an absolute-value macro on the array elements.
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. The target takes each absolute value as `c.le.s; bc1fl next; neg.s` (the
negation in the likely slot).

The source change, and the measured result before and after (scores, the judge used): in the macro,
`(!((p)[i] >= 0.0f) ? -(p)[i] : (p)[i])` gave `bc1t; nop; neg.s` (600, the app's judge); written
`((p)[i] >= 0.0f ? (p)[i] : -(p)[i])` it is exact (0, recorded by the app). The same value, NaN included.

Failed experiments that would otherwise be repeated: `< 0.0f ? -v : v` 2400, `> 0.0f ? v : -v` 1200, a `static inline`
helper with two returns 5925, and `ABSF(1) < ABSF(0)` instead of `ABSF(0) > ABSF(1)` 90. `prove_chain.py
--families all` from the 600 found no improving child among 55.

What is controlled evidence and what is one function: one function. The library's JSON rule
`negated_ternary_test_arm_swap` (decomp-repair #4585) now makes the change, in the body and in `#define`s above it;
its child from the 600 judges 0.
