---
title: A 2D radius test reuses one difference local and sums the squares in a second (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 25-instruction leaf returning whether
`(x, y)` lies within `radius + r` of a centre. The target reuses one float register for both differences and the
radius, and has a `nop` before each `mul.s` (so `-g`). Profile: gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

The source change, and the measured result before and after (scores, the judge used): m2c's three locals
`dx = ..; dy = ..; r = ..; ((dx * dx) + (dy * dy)) <= (r * r)` became
`d = ..; sq = d * d; d = ..; sq += d * d; d = ..; sq <= (d * d)`. The app's judge: draft 350 under the old profile,
50 (registers only) under `-g`, 0 with the change. decomp-repair rule `float_radius_test_reused_difference` (#4530).

Failed experiments that would otherwise be repeated: separate `dx`, `dy`, `r` locals (initialised or assigned,
`radius += r`, `if`/`return` forms) all give the same 50.

What is controlled evidence and what is one function: one function.
