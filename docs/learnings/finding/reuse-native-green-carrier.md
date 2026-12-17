---
title: Reusing a green channel temporary across native draw cases
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The existing reuse_rgb565_shade_across_switch_arms repair reused a
halfword temporary from another switch case for a native triangle's
first RGB565 green value. The destination has a fresh definition in
the edited case and its next read packs the same green value.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked
score went from 36,201 to 36,200 and the frame stayed at 0x1a8.
Reusing halfwords from other color channels in the same case either
tied the old score or made it worse. The existing repair generated
the exact candidate with the normal registry.
