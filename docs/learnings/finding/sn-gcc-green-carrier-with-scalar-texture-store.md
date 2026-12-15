---
title: exchange green shade and a texture coordinate written through a halfword pointer
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A renderer decoded RGB565 green and the scaled high byte of an unsigned
texture word into signed halfwords. The texture coordinate was written
to the S field at byte offset 8 through a halfword pointer. The green
value was read at the following packed red/green store.

Exchanging the local carriers lowered the linked score from 53,338 to
53,336. The two stores kept their operands, types and order. Both values
are nonnegative and fit a signed halfword. The stack frame stayed at
0x1C8. The measured score is an observation on one renderer.
