---
title: SN GCC 2.7.2 schedules late vertex depth after three adjacent scoped stores
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A projected vertex path evaluated its negated depth early and wrote S, T, red-green, blue-alpha, and depth in that order in C. The emitted depth store preceded blue-alpha.

Putting each of the contiguous S, T, and red-green writes in its own single-iteration scope kept the source operations in place and emitted blue-alpha before depth, as in the target. The previously measured app score of 66,901 fell to 66,580. The 11,787 instructions and 0x190-byte frame were unchanged.

Applying the same three scopes to a neighboring projected path on the winning candidate raised the private score from 66,400 to 75,909. The scheduling response was specific to the measured path and its surrounding allocation.
