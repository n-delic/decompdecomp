---
title: Extending a staged depth temporary to the preceding vertex
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

In one projected quad arm of an N64 renderer, the middle vertices already
used a signed halfword temporary for their negated depths. The first vertex
now uses that same temporary immediately after its y store and writes the
low halfword after its texture and color stores, before advancing the
output cursor. The following vertex starts with a fresh assignment.

The live byte judge saved 61,685 from 61,690 on
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The first vertex
uses a scalar halfword store at texture offset 8. Keeping that store in its
original position permits the same depth staging as the neighboring
vertices.
