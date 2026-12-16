---
title: Widening a loop test with a direct signed-halfword guard
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A triangle renderer loaded a signed halfword into its countdown variable and entered the loop only when the count was positive. The latch subtracted one, advanced an unrelated address, and wrote the decremented count back. Comparing the temporary at its full width preserved the branch because the truncated and full values agreed throughout the loop.

The fallback alternated two scalar byte writes with two record-member byte writes, all to independent locals. Moving the first member write ahead of the first scalar write, together with the wider latch comparison, improved the linked score from 43,236 to 43,138. SN64 GCC 2.7.2 as0001 with `-G0 -mips3 -O2 -mgas -meb -mhard-float` kept the `0x1D8` frame and emitted 11,827 instructions instead of 11,828. The change also exchanged two stack destinations in the fallback, leaving those stores different from the target.
