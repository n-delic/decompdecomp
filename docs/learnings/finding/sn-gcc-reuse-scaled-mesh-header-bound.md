---
title: Reuse an expired mesh-header slot after scaling the depth bound
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected triangle selected its raw lower depth in a signed local,
shifted that value, and used the result through the clipping guards.
Keeping the local through the shift and placing the shifted value in
the expired mesh-header union member improved four register operands
in the measured bounds block.

The isolated linked score decreased from 58128 to 58108. Using the
union member for both the raw and scaled bound in this arm scored
58588. The shift reads the raw local before the union member takes
over as the carrier.
