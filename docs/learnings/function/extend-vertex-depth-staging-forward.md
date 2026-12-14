---
title: Extending a signed depth temporary to the next vertex
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

The second vertex of a native triangle in an N64 renderer can reuse the
same signed halfword depth temporary as the first vertex. The first
vertex already completed its depth store and cursor advance. The second
vertex captures its own negated depth after writing y and writes the
halfword after the texture and color fields, immediately before advancing
the cursor.

The live byte judge saved 61,650 from 61,685 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The candidate
frame stayed at `0x1a8`.
