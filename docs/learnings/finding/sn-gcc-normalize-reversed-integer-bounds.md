---
title: Restore the staged comparison of reversed integer bounds
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected triangle selected its signed near and far depths by seeding
the lower bound from the second depth, seeding the upper bound from the
first, and comparing the original depths. Restoring the first depth as
the lower seed and comparing the staged upper and lower variables
preserved the range. All 44 instructions in the measured depth-bound
window match after the rewrite, up from 26.

Keeping the lower bound's existing union member lowered the isolated
linked score from 58313 to 58273. Sharing the neighboring triangle's
lower-bound local gave 58278. The staged comparison can be tried
independently of changing the storage used for the clamp.
