---
title: Reorder mixed vertex texture halfword stores
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-19
---

A projected quad overlay wrote its S coordinate through a known
signed-halfword narrowing helper and its T coordinate through a
halfword pointer at byte offset 10 of the same vertex. Moving the
T store immediately before the S store reduced the linked score
from 23,855 to 23,635.

The compiler scheduled the Y negation, Y store, and depth load in the
target order. All three became exact, raising the number of exact
aligned instructions from 10,472 to 10,475. The 0x190-byte stack frame
and 11,854 emitted instructions held. A fresh link reproduced the full
comparison. Moving the depth store instead tied the original score,
and staging the blue component early scored 24,440.

The repair checks the vertex layout, the narrowing helper, and the
two scalar locals before offering the adjacent store swap. Both
coordinate stores address separate halfwords of the same vertex.
