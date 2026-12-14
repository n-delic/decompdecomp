---
title: Delaying the T store until the native vertex cursor advances
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

In a native quad case of an N64 renderer, moving the third vertex's T
halfword store from immediately after S to after the color and staged Z
stores reduced the live byte score from 60,033 to 59,908 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

The T value comes from a non-escaping local and the stores write
distinct members of the same record. The cursor still advances after
the complete vertex is written.
