---
title: Storing a scaled halfword before its signed saturation check
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

A projected quad case in an N64 renderer computed a blue channel
with an integer scale and assigned the saturated halfword through
a conditional expression. Assigning the scaled halfword first
and then overwriting it when the signed comparison reaches 256
reduced the live byte score from 59,883 to 59,673 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

The comparison still reads the signed low halfword of the same
scaled result. The unsigned halfword destination is a non-escaping
local and holds either the converted result or 255 when the guard
finishes.
