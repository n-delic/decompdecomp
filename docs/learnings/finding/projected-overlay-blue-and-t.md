---
title: Exchanging blue and texture T halfwords in a projected overlay
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The second overlay vertex's blue value and the third vertex's T
coordinate fit in either signed or unsigned halfwords. Exchanging the
two assignments and their corresponding uses kept the packed color
and texture values unchanged.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score dropped from 35,743 to 35,539 in the same 0x1a8 frame. The compiler
emitted the previously missing blue halfword spill and reload and
matched a later depth negation exactly. The blue value still used a
different stack offset from the target.

The released `exchange_overlay_blue_coordinate` repair emits this
source change.
