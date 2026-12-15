---
title: Complete the RGB565 red and green pair before the other green
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

One overlay extracted red and green from one packed input with a green
extraction from a different input between them. Moving the current green
up one statement kept the pair together and reduced the isolated linked
score from 58624 to 58619. The second input's green and red then followed.

Moving the other input's red between its green and the current pair
regressed. The repair requires the packed inputs and the affected
destinations to be separate ordinary halfword bindings.
