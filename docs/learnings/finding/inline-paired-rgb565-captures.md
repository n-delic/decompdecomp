---
title: Inline consecutive RGB565 captures into their halfword commits
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The red and green decodes in a projected draw first wrote word
temporaries, then immediately converted each to its output
halfword. Folding each decode into its halfword assignment
gave both shifts and the later red multiply the target registers.
The candidate still held the resulting red and green values in
registers where the target emitted halfword stores.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 29,116 before and 29,101 after.
The masks retained their target order and the instruction count
stayed the same.
