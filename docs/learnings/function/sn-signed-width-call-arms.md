---
title: SN GCC changes width allocation with identical draw-call arms
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 text routine reads two signed geometry values from a selected
table pair. It combines the second value with half an existing
glyph width, rounded toward zero, and passes the result to a draw
call. The saved score was 80 under the existing profile.

The source stages the first table read, shifts the existing width
into a word and separates its signed halfword value from its sign
bit. It uses the signed halfword to adjust the first draw argument.
At the join it adds the sign bit before the arithmetic right shift,
which preserves rounding toward zero. The second table read stays
in its original path and the argument calculations use those same
values.

The exact source compares the second table result and the already
computed width, with the same draw call in both arms. The comparison
uses only locals and adds no reads or side effects. The app verified
a linked score of 0. This case uses the equal-arm shape to change
register allocation around the call.

The isolated replay reproduced 80 on the saved source. The corrected
width arithmetic with a single call scored 275. Restoring the
identical arms with that same arithmetic scored 0. The comparison
and its placement are measured for this function.
