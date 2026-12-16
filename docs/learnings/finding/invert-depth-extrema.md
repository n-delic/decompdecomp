---
title: Exchanging the default assignments in a depth comparison
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A two-input depth comparison initializes the smaller and larger bindings with opposite inputs, then exchanges the assignments when the assumed ordering fails. Choosing the other ordering as the default and reversing the comparison preserves both extrema, including when the inputs are equal.

The linked score decreased from 43,494 to 43,409 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. Seventeen additional instructions aligned after branch destination normalization. The change restored the target's registers for the depth sum, product and several following extrema decisions. Both candidates emitted 11,827 instructions and had a `0x1D8` frame.

The edit applies when the two compared inputs and the scalar and record destinations are distinct local objects. It preserves the order of the two writes in the conditional arm.
