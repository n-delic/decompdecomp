---
title: Staging a screen depth across scalar texture writes
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Keep the input vertex's depth read before the S and T writes.
Convert its sign after the writes and express those writes as
halfword accesses to the known output record offsets.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the linked score moved
from 38,185 to 38,112. The emitted instruction count stayed at
11,834 and the frame stayed at 0x1a8. Moving the sign conversion
alone produced the previous score. These measurements come from
one native renderer.
