---
title: Ordering the two assignments in a guarded depth comparison
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A triangle depth calculation starts with separate minimum and maximum bindings. If the first input is less than the second, it updates the minimum's local record member and the maximum's scalar local. Swapping the two adjacent assignments inside the branch retains both values.

The linked score fell from 43,584 to 43,494 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The maximum moved to the target's `$a0` through the comparison, right shift and following threshold test. Other loads still used different registers, and the candidate emitted one additional instruction. The candidate frame remained `0x1D8`.

The rewrite checks that the pure input reads are independent of the scalar and record destinations, and that both destinations are ordinary unescaped locals.
