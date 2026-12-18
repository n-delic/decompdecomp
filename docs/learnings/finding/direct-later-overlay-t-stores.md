---
title: Direct later overlay T stores
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A neighboring overlay path in an N64 renderer uses direct assignments for
the second and third vertices’ T halfwords. Both captures still multiply a
texture byte by 16, so the values fit in either the signed word or unsigned
halfword carrier. The vertex member handles the narrowing.

Exchanging the two captures and their complete reads lowered the linked
score from 28,085 to 28,075. The third coordinate’s scale and store gained
the target register. The second coordinate still differs at its scale and
store. The 0x198-byte frame and 11,843 emitted instructions were unchanged.
The profile was `-G0 -mips3 -O2 -mgas -meb -mhard-float`.

The repair starts searching at the first captured coordinate’s own store.
A non-overlapping scan started at the decode can consume that store as the
end of the preceding pair and miss the intended pair. The test includes
three consecutive direct T stores. The preceding store remains untouched.
