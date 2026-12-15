---
title: reuse a native blue halfword from other switch arms
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native renderer kept the third vertex's blue channel in a scoped
signed halfword. Other switch arms used a function-scope signed
halfword for bounded blue values. The masked channel scaled by eight
is nonnegative and at most 248.

Reusing the function-scope halfword in the first arm lowered the
linked score from 53,004 to 52,949. The packed color store retained
the same high-byte value. The stack frame stayed at 0x1C8.

The repair checks that the donor lifetime is initialized separately in
each arm and absent from the selected arm before the exchange. The
linked score is an observation on one renderer.
