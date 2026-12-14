---
title: Moving a texture coordinate ahead of a packed vertex color store
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

An N64 renderer's projected overlay wrote a normalized S coordinate,
a packed blue-and-alpha halfword, and the T coordinate. Moving T ahead
of S lowered the live byte-judge score from 60,765 to 60,709 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The S and
color writes stayed in their original relative order.

The stores write distinct halfwords. The color calculation reads a
scalar local and a byte member of an unescaped local record.
