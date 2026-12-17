---
title: Replaying the paired RGB565 capture fold in a projected triangle
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The released `inline_paired_rgb565_captures` repair inlined the
second red and green captures in one projected triangle arm.
The new allocation made four shift and multiply rows exact in
that arm and four more in another projected triangle arm. Both
first-green spill stores gained the target register and kept a
different stack offset.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 29,101 before and 29,043 after.
The two neighboring quad folds each tied the starting score.
