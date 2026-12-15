---
title: Advance the shifted blue extraction before green and the next load
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

One native triangle extracted red and green, loaded the next packed color,
and then obtained blue from the preceding color with a shift and mask.
Moving blue immediately after red lowered the isolated linked score from
58328 to 58313. The green assignment and the next halfword load retain
their order.

Delaying the same blue assignment past the next red and green assignments
did not improve this site. The repair checks the ordinary local bindings
and rejects a neighboring load whose address reads the blue destination.
