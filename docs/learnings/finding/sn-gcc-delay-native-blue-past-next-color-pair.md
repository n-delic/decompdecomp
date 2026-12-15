---
title: Delay a native RGB565 blue extraction past the next red and green
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native triangle loaded its next packed RGB565 color before extracting
blue from the preceding word. Moving that blue assignment past the two
independent red and green extractions of the newly loaded word reduced
the isolated linked score from 58429 to 58328. The packed load and the
order of the paired red and green assignments stay in place.

Moving blue only one statement earlier regressed. The repair requires
ordinary distinct local bindings for the packed inputs and the channel
outputs, and the same checked halfword accessor.
