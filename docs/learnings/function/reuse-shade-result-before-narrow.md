---
title: Reusing a shade result clamped before narrowing
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

In an N64 renderer's second group of projected colors, a red component is
multiplied by a common scale and divided by 4096. The result is compared as a
signed word, capped at 255, and then assigned to a halfword. The following
green and blue components compare the same kind of result with the cap.
Green copies the halfword before its clamp and blue uses a conditional
expression for the halfword assignment.

Keeping all three calculations in the red component's signed temporary
lowered the saved byte-judge score from 62,115 to 61,805 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The scratch
judge reproduced both scores. No comparison, cast, or assignment moved.
The candidate's frame remained `0x1a8`.

Reusing only the green result scored 61,935. Reusing only the blue result
tied at 62,115. Those comparisons and the combined score come from one
renderer and one compiler profile.
