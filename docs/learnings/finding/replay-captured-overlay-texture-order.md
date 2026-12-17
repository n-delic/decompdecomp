---
title: Texture store order after capturing the following overlay vertex
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

With the next overlay screen pointer already captured between the
preceding color stores, placing the second vertex's S store before
its T store aligned their output offsets with the target. The
source registers still differed for both stores.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 29,450 before and 29,440 after.
Only the two halfword store positions changed. Reordering either
of two earlier texture pairs measured 29,590 and 29,605.
The released `reorder_vertex_texture_halfwords` repair generated
the accepted source.
