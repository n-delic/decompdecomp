---
title: Use a bounded while test for a signed-halfword countdown
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected face loop loads a signed halfword into its word counter and
guards a do-while whose final statement decrements that counter. Writing it
as a while loop with a signed-halfword comparison and a direct word
decrement reduced the isolated linked score from 58469 to 58429.

The word-width while tied the starting score. Applying the halfword while
to the analogous other projected loops regressed. The repair requires that
the entry guard contain only the loop and that the decrement's temporary
have no uses outside the loop tail.
