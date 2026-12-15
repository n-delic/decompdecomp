---
title: exchange a signed green halfword and a later red channel
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

An RGB565 decoder stored green for one vertex in a signed halfword and
red for the next vertex in an unsigned halfword. Green from the mask
and shift is at most 252. Red is at most 248. Each halfword preserves
both nonnegative values.

Exchanging the two initializers and their sole reads lowered the linked
score from 54,001 to 53,897. The first value still supplied the low part
of its packed red/green store. The later value still supplied the high
part of its own packed red/green store. The frame stayed at 0x1C8.

The repair checks the local bindings, the two initialized lifetimes
and their use sites. The linked result is an observation on one renderer.
