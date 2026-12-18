---
title: Exchange green and blue carriers in one native triangle arm
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A native triangle staged the red high byte in a scalar before it
added green. Its green and the following vertex's blue were bounded
RGB565 components held in halfword locals. Exchanging the complete
green and blue assignments and reads restored both target blue
instructions in `$fp`.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
the linked score moved from 28,626 to 28,616. The linked instruction
count stayed at 11,843 and two more rows matched exactly.

Applying the same exchange in both triangle arms in a single
candidate scored 42,661. Separate switch-arm lifetimes support the
source rewrite, while the compiler still allocates registers across
the whole function.
