---
title: Testing a signed halfword countdown as a signed word
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A mesh loop sign-extended its face count from a halfword into a signed
word local. The positive test admitted counts from 1 through 32,767,
and each iteration decremented the local once. A signed word comparison
tested the same range and removed the extra left shift at the loop
back edge.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score improved from 34,598 to 34,498 in the same 0x198 frame.

The `widen_signed_halfword_while_countdown` repair requires the signed
load, the guarded countdown, and a single decrement. It checks for
other count uses, escaped addresses, and jumps into the loop body.
