---
title: Restoring signed staged depth at the vertex store
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A vertex writer staged a signed depth halfword before writing texture and packed color fields. Keeping the signed input bits until the depth store let the compiler load them into the target register. Assigning the negated halfword back to the private staging local as part of the store preserved its value for subsequent code and also selected the target register for the depth store.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score went from 42,106 to 41,971 with plain delayed negation and to 41,961 with the assignment to the staging local at publication. All three candidates emitted 11,827 instructions and used a `0x1D8` frame. The last candidate matched both the target load and store operands for this depth. An independent compile reproduced its score and diff rows. These measurements cover one renderer.
