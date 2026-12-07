---
title: Copy a rotated coordinate after an independent null guard
kind: finding
compiler: SN N64 GCC 2.8.1
evidence: observation
date: 2026-12-01
---

A 516-instruction N64 particle renderer copied a rotated coordinate into an
integer local, then loaded a particle pointer from an object and returned
when the pointer was null. The copy was used only in the rendering loop.

Moving only that copy below the null-return guard lowered the running ROM
judge's score from 1312 to 1222 with the `sn-n64-281` compiler and
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. The same edit
lowered the diagnostic trial from 1067 to 977 with `-mfp32` replacing
`-mfp64`. The pointer load and the coordinate calculation stay in place.

The edit changed instruction scheduling around the last rotation and
pointer load. The diff lost one extra instruction and one operand mismatch.
Delaying the first vertex's Z-coordinate store removed three differing rows
in that region, but raised the overall score. Separating the repeated
vertex sums into temporary values also raised the score.

These are paired judge measurements on a single function and two compiler
profiles. The cause of the scheduling change is a hypothesis, and the
function still differs. The repair is in decomp-repair pull request #2432.
