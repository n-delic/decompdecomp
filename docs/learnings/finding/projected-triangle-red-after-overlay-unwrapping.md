---
title: Replaying a triangle binding exchange after unwrapping overlay stores
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

An earlier 0x1a8 build regressed when the first red component and a
later texture coordinate exchanged their locals. After unwrapping the
adjacent payload assignments of a different overlay arm, the same
exchange improved the 0x1a8 build from 34,867 to 34,120.

Both measurements used `-G0 -mips3 -O2 -mgas -meb -mhard-float` and
independent linking. In the later build, the red spill and reload
matched at stack offset 0x96. Several nearby shade and fog loads
also matched.

The existing `exchange_triangle_red_and_texture_halfwords` repair
emitted the exact source for the later improvement.
