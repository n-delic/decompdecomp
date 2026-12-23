---
title: A float ratio's denominator held first in the local the arms assign (KMC GCC 2.7.2 -O2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 160-instruction N64 effect fade computes `t = (a - b) / (c - b);` and then picks `w` from `t` in an if/else. The
target subtracts the denominator into `$f0` first, then the numerator into `$f2`, and divides in place.

Writing `w = c - b; t = a - b; t = t / w;` (`w` is assigned again in both arms) took the app judge from 15 to 0. The
one-line ratio, `fade = c - b; t = (a - b) / fade;` (30) and `t = (a - b) / (fade = c - b);` (30) are not exact.

The same function also needed `-g` (nops before `mul.s`), typed float externs and a float third argument, the
negated if ladder written as nested ifs, and a counted `for`. decomp-repair rule `float_ratio_numerator_in_place`
writes the ratio; this is one function's evidence.
