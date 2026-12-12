---
title: Stage the shifted color byte before packing it with opacity
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: stage_output_high_byte
date: 2026-12-12
---

An N64 renderer combines a blue byte from the current overlay color
record with a previously saved opacity byte. Capturing the blue byte
shifted left by eight in an `s32` local, then adding the opacity to that
local, changed the register assignments for the packed store. Capturing
the unshifted byte in a `u8` local left the linked score unchanged.

On the exact linked judge, staging the first blue and opacity store in
one projected triangle path reduced the score from 84,148 to 84,123.
Applying the same repair to the corresponding store in another path
reduced it to 84,098. Both scores came from the project's saved profile.
The production repair emitted the exact C candidate at each step.

Staging the second store in the first path instead scored 84,178 from
the 84,123 seed. The repair offers each store independently so the
judge can keep the change selective.
