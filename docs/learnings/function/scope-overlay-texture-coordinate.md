---
title: Scoping a texture coordinate to the overlay branch
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

An N64 renderer used the same signed halfword local for the first
texture coordinate in six independent output phases. Giving the
projected quad overlay its own signed halfword local lowered the live
byte-judge score from 61,295 to 61,290 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The overlay
local is declared at the start of its branch. The byte load, scale,
and vertex store keep their original order.

Declaring the coordinate at the case level as either a signed halfword
or a signed word tied at 61,295. The overlay-local candidate retained
the 0x1a8-byte stack frame.
