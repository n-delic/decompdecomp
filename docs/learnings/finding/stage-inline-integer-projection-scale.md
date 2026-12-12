---
title: Stage integer projection scale arguments in an inline helper
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: stage_integer_projection_scale
date: 2026-12-12
---

An N64 renderer widens a rotated position into a three-word work
vector. It feeds the signed depth difference from the camera to an
external scale routine, then uses the same camera to adjust the work
vector. The target instruction sequence loads the depth member
after the three vector stores.

Move the camera pointer capture below the three stores, and put the
external call and its signed argument expression in a small
`static __inline__` helper. Leave publication of the result in the
caller. On the projected quad paths, this reduced the linked score
from 82,459 to 80,059 and kept the 0x190-byte stack frame. Moving the
capture alone scored 82,795. The combined source change placed the
camera depth load after the three stores and removed a difference
in the subtraction's operand register.

Adding the helper to the triangle paths scored 79,049 with a separate
camera reload preserved. At the site with that second load, passing the
saved camera pointer directly to the scale helper and keeping the
capture for the adjustment call scored 78,854. Both accesses remain
present in that source. The function still had register and stack-slot
differences at this score.
