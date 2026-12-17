---
title: Exchanging adjacent native texture coordinate carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native quad renderer put the third vertex's T coordinate in a spilled
signed halfword and the fourth vertex's S coordinate in an unsigned
halfword allocated to a register. Both came from a byte of a captured
texture word multiplied by 16. Exchanging the two private local names at
their definitions and uses preserved the value range and store order.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score improved
from 39,359 to 39,168. The shift and store for the third vertex's T
coordinate matched the target's allocation to `$t7`. The fourth
vertex's S coordinate still differed. Both candidates emitted 11,829
instructions with a 0x1d8 frame.

The repair checks the two definitions and uses in the switch arm and
requires the high-byte input to be an unsigned halfword.
