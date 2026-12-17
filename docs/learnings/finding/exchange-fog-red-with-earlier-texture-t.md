---
title: Exchanging a fog red channel with an earlier texture coordinate
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native quad draw used one private halfword for an early T coordinate
and another for a later RGB565 red channel. The red channel was read both
by a fog alpha calculation and by the packed color write. Swapping the
definitions and the three uses preserved both expressions and the order
of the output stores. The decoded red channel ranges from 0 to
248 and the scaled texture coordinate from 0 to 4080.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score improved
from 39,168 to 39,163. The texture shift matched its target register.
The red channel still used a different register. Both candidates
emitted 11,829 instructions with a 0x1d8 frame.
