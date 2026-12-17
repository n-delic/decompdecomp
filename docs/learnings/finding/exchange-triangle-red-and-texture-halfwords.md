---
title: Exchanging a triangle's first red and second texture T carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The projected triangle base draw stores an RGB565 red channel and
later scales and clamps it. A separate texture T comes from a
scaled byte. Exchanging the carriers keeps the same signed
multiplication and unsigned color packing. The red decode and both
clamp writes use the original halfword at offset 0x96 after the exchange.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the linked score fell
from 38,112 to 37,793. The stack frame stayed at 0x1a8. This
observation comes from one projected triangle path.
