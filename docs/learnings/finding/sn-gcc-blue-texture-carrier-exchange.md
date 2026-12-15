---
title: exchange bounded blue and texture halfword carriers
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

In one native quad draw arm, an unsigned halfword held the decoded
RGB565 blue channel and a signed halfword held a texture coordinate.
The color expression `(word & 0x1F) * 8` produces values from 0 through
248. The texture expression `(word & 0xFF) * 0x10` produces values
from 0 through 4080. Either scalar type represents both ranges and
promotes them to the same integer value at the consuming expressions.

Exchanging the two assignments and their corresponding reads retained
the color packing, texture store and source statement order. The app's
linked score improved from 55,352 to 55,288. The compiler removed a
halfword spill store in the texture decode, and the following palette
lookup and shade decode scheduled differently. The emitted function
went from 11,812 to 11,811 instructions with the same 0x1C8 frame.
Exchanging the first red with second T or the second red with third S
in the same arm regressed to 55,432 and 57,805 respectively.

The repair checks that both locals are private and initialized in
every arm that uses them. Its fixture exercises the paired substitution
and checks that incompatible storage, an escaping address or a jump
past a definition prevents it. The linked score change is an
observation on one N64 function.
