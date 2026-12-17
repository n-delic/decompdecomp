---
title: Reusing a consumed depth temporary for a native vertex tail
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native draw reused a texture-coordinate halfword to pass the last
vertex depth to an inline tail writer. Moving that depth into a
signed word that had already been used for earlier depth stores
removed an extra stack store. The explicit halfword conversion
and the output store stayed in place.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently
linked score improved from 36,068 to 35,948 in one N64 draw function
and the frame stayed at 0x1a8. Applying the same idea to the preceding
vertex alone made the whole-function score worse despite fixing
that vertex's depth store.
