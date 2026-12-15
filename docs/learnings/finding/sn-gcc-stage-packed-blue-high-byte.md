---
title: Stage a packed blue halfword before a neighboring vertex store
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

An N64 renderer formed the blue and alpha halfword of an overlay vertex
by scaling a masked five-bit component and adding the low alpha byte.
The scaled blue portion ranges from 0 to 63488 and fits in an unsigned
halfword.

Computing the high blue portion in an unsigned halfword immediately before
the neighboring red and green store lowered the linked score from 59020 to
59005. The red and green, depth, blue and alpha writes kept their original
order. Computing the same value beside the earlier color decode scored
68398. Both trials used the same compiler profile and renderer. The function
remained open.

The `stage_packed_blue_high_byte` repair recognizes this packed expression
and verifies that the captured input is an ordinary scalar with a unique
visible declaration.
