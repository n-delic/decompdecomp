---
title: Outline a projected shade scale and clamp
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected quad in an N64 renderer calculated a signed fixed-point shade
component, capped it at 255, and then copied it to an unsigned halfword. The
next component immediately overwrote the signed result temporary.

Putting the multiply, division by 4096, cap and narrowing conversion in a
static inline helper lowered the linked score from 59164 to 59035. The helper
returns the halfword to the original destination. The next component's
assignment remains in place. Passing the halfword destination by pointer to a
helper that stores the result before the cap instead scored 109143. The
function remained open.

The repair is `outline_scaled_halfword_clamp`. It checks the scalar types and
the adjacent overwrite before removing the old temporary assignment. The
linked scores describe one renderer under the compiler profile above.
