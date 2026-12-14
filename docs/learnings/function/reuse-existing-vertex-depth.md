---
title: Reusing a short depth temporary in a three-vertex run
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

In an N64 renderer, reusing a signed halfword depth temporary from other
render paths lowered the live byte-judge score from 61,725 to 61,690 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The first
vertex reads and negates its depth after the y coordinate and writes the
low halfword after the texture and color stores, before advancing the
output cursor. The scratch judge gained seven exact aligned rows in the
inspected triangle region.

The same write order with a fresh halfword in the run, a fresh signed word
in the run, or a fresh function-scope signed word each scored 61,725. The
existing temporary had paired assignments and reads on other paths, with
each read preceded by a fresh assignment in the same vertex payload.
