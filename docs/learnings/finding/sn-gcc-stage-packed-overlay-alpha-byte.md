---
title: Stage the masked alpha byte after a packed blue capture
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

An N64 renderer already held the high blue portion of an output color in
an unsigned halfword. The final color store added a masked alpha byte.

Capturing the masked alpha in an unsigned word immediately after the blue
capture lowered the linked score from 59005 to 58959. Using an unsigned
halfword in the same position scored 59005. Moving the unsigned word
capture before the blue capture scored 59010. The vertex stores kept
their order and the function remained open.

The `stage_packed_overlay_alpha_byte` repair verifies the ordinary alpha
scalar and the contiguous sequence of output stores. These scores cover
one renderer under the compiler profile above.
