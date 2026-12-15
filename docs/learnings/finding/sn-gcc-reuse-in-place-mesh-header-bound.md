---
title: Reuse an expired mesh-header slot for an in-place depth bound
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected triangle chose signed depth bounds, shifted the lower
bound in its own local, and clipped the range before drawing. Giving
that local the union member whose mesh-header pointer had expired
changed the compiler's register allocation in the bounds block.

The isolated linked score decreased from 58278 to 58128. All 49
instructions in the measured depth-bound window match after the
change, up from 38. The storage reuse relies on each arm assigning
the bound before using it and on the selected arm having no other
live use of the union member.
