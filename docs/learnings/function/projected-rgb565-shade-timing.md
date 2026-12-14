---
title: Projected RGB565 shade and workspace lifetimes
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

An N64 renderer's projection and shading switch compiles with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.
The target has 11,875 instructions. The live byte judge improved from 64,039
to 63,611, with the candidate shrinking by one instruction to 11,783.

Two adjacent projections reuse a pointer to their common scratch vector.
The first green shade in that switch arm reuses the existing halfword carrier.
In the two preceding arms, delay the second red halfword assignment. In the
first arm it follows the second green assignment. In the next it follows the
last shade decode before the scale branch. The projection arm also clamps the
scaled second red word before narrowing it to the halfword carrier. The later
triangle arms use distinct word temporaries for the second red extraction.

The combined candidate keeps the face cursor in `s4`, the projection matrix
in `s2`, and reload scratch in `s5` and `t9`.
The scratch judge reproduced the live score with the same compiler and flags.

Reusing just the projection pointer on the 64,039 candidate scored 71,463.
Moving only the scaled clamp before the narrow store scored 94,912.
The pointer, green reuse, and both delayed red assignments with the old clamp
scored 64,355. Restoring either previously shared red temporary in the
winning arrangement raised the score above 92,000. Restoring the shared
green extraction tied. The allocation observations come from this one
function and do not isolate all of the compiler's scheduling decisions.
