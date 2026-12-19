---
title: Defer both projected blue copies to the multiply
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

Two projected quad paths decoded the second vertex's RGB565 blue
component into an unsigned halfword and copied it to the draw
halfword. One path assigned the scale quotient directly and checked
the signed halfword. The other held the quotient in a local before
committing it and clamping the signed result.

Both paths can decode directly into the draw halfword and copy the
unscaled value into the raw halfword just before its sole multiply.
The blue decode is at most 248, so the signed casts in the original
copies preserve its value. Each multiply and clamp keeps its original
types and order.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score moved
from 23,529 to 23,399 with both edits. The in-place quotient path
alone scored 23,848 and the staged quotient path alone scored
24,036. The joint candidate kept the `0x190` frame, emitted
11,855 instructions instead of 11,853, and increased the number
of aligned exact target instructions from 10,481 to 10,524.

The linked results are from one function. The repair fixture covers
two arms with different clamp forms and rejects an intervening
draw-halfword read or a still-live raw value.
