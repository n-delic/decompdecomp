---
title: Separating the default alpha byte assignments
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A chained default value went to two byte locals and two byte
members of separate local records. Writing each assignment on
its own and placing the two scalar assignments together let the
compiler issue the byte stores in the target order.

With the sn-n64-272-0001 compiler and flags
-G0 -mips3 -O2 -mgas -meb -mhard-float, independent linking measured
30,448 before the change and 30,446 afterward. Only the two stack
store offsets at 0xE7 and 0xF7 changed. On a separate candidate
with the target's 0x190 frame, ordering the scalar assignments
together advanced the exact opening from 464 to 470 instructions.
