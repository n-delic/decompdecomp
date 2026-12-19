---
title: Reassign native triangle red, green and texture T together
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

A native triangle keeps its first RGB565 red, second texture T, and
second RGB565 green live at the same time. A sibling arm already uses
a signed halfword for the second green. In the selected arm that
halfword is free.

Move first red into the former texture T carrier, texture T into the
former green carrier, and green into the sibling's green halfword.
Change each definition and consumer together. The red channel is
at most 248, the texture coordinate is at most 4080, and green is
at most 252. All three fit the destination signed halfwords, so
the integer promotions and writes produce the same values.

With SN GCC 2.7.2 (sn-n64-272-0001) and
-G0 -mips3 -O2 -mgas -meb -mhard-float, the six identifier changes
lowered the linked score from 22,798 to 22,477 and made three more
comparison rows exact overall. The emitted instruction count was
11,854 in both builds. The previous registry proposed 1,080
candidates from the starting source without this combined edit.
