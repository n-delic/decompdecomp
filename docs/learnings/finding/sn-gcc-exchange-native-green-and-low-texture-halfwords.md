---
title: exchange native green and low texture halfwords
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native renderer kept decoded RGB565 green and a scaled texture
coordinate in halfword locals. The green component was at most 252.
The coordinate came from the low eight bits of a texture word multiplied
by sixteen, giving a range of 0 to 4080.

Exchanging the carriers in one switch arm kept both values unchanged
through integer promotion. The green component still entered the packed
color store and the coordinate still went to the later T store. The
linked score fell from 52,488 to 52,432 with the frame still at 0x1C8.

The permuter checks that each lifetime stays within the arm, the reads
follow their assignments, and neither carrier escapes. The linked
result was observed on one renderer.
