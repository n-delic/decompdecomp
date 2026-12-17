---
title: Splitting the shifts for a captured blue halfword
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A vertex writer captured a blue halfword before loading the next
vertex pointer, then shifted it left and arithmetically right while
packing the current vertex. Performing the unsigned left shift at
capture time and the signed right shift at the store moved the
generated halfword reload before the next pointer load.

With sn-n64-272-0001 and flags
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking measured
30,040 before the rewrite and 29,980 afterward. The frame stayed at
0x198 and both builds emitted 11,840 instructions. The C retains the
same capture, color writes, and next-pointer read order.
