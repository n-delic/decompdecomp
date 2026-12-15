---
title: Reuse a native green halfword for the fourth S coordinate
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native quad decoded the third vertex's RGB565 green into a function-local
halfword and the fourth vertex's S coordinate into a case-local signed
halfword. The two values were independently initialized in that arm, with
the coordinate obtained from the high byte of an unsigned halfword times
16, so it was always in the range 0 to 4,080.

Move the green to its own unsigned case local and hold the fourth S in the
existing function halfword. Keep the decoding, packing, cursor advances
and typed fourth-vertex call in place.

The linked judge improved from 57,080 to 56,676. Both candidates emitted
11,806 instructions with the same 0x1c8 frame. The new candidate gained
three exact aligned rows and reduced the aligned row count by three.
Moving the coordinate assignment until after the third vertex or using a
different existing green binding regressed in this configuration. This
is an observation on one function and compiler profile.
