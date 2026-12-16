---
title: Committing a narrowed shade after testing its quotient
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected shade calculation divided a signed product by 4,096 into a 32-bit temporary. It copied the quotient to an unsigned halfword, then overwrote the halfword with 255 when the quotient narrowed to a signed halfword was at least 256. Putting the original copy in the clamp's `else` branch kept the same test and output bits.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score decreased from 43,774 to 43,584. The compiler changed this test from a branch-likely instruction to the target's ordinary `bnez`. The candidate still put a register move in the delay slot, and the original had an earlier halfword spill. The frame remained `0x1D8` and both candidates emitted 11,826 instructions.

Exchanging the destination with a spilled texture-coordinate binding instead increased the score to 46,116 and reduced the candidate frame to `0x1D0`. The branch and the storage assignment each need evidence from the target.
