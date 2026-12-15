---
title: Reuse a finished draw shade for an overlay texture coordinate
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

An N64 renderer used an unsigned halfword shade in its base draw, then
decoded an unsigned texture byte multiplied by 16 for a later overlay.
The shade had no remaining reads when the overlay loaded the coordinate.

Assigning the overlay coordinate to that shade variable and removing the
unused coordinate declaration lowered the isolated linked score from
58959 to 58954. The stack frame grew from 0x1c0 to 0x1c8. The
coordinate load and normalized vertex store kept their original
positions, and the function remained open.

The `reuse_draw_shade_for_overlay_texture` repair checks the two scalar
bindings, the bounded texture decode, and control flow across the two
phases.
