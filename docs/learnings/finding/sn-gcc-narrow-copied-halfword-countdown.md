---
title: Narrow a countdown copied from its guarded halfword input
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

One face loop guards entry using the signed halfword load's temporary and
copies that value into its word counter before entering. A scalar setup
assignment inside the guard leaves both values alone. Casting the
decrement result to a signed halfword in the loop comparison reduced the
isolated linked score from 58504 to 58469.

The direct-load form of the repair had already lowered two other loops from
58579 to 58504. Applying the cast to the tested projected loops regressed.
The copied-load form checks that the loaded value and the counter remain
unchanged between the load, the copy, and loop entry.
