---
title: weight projected quad shade products
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

A renderer applied one fixed-point scale to the shade channels in
three projected quad arms. Two arms had 12 inline signed multiply
and divide assignments. The third used an existing helper for one
channel and had 11 inline assignments.

Wrapping each inline product assignment in a separate
`do { ... } while (0)` lowered the linked score from 51,486 to
51,077. The app recorded 51,077. Both candidates emitted 11,814
instructions and used a 0x1c8 stack frame. The linked diff changed in
one region of the third quad arm. The compiler's allocation dump showed
higher reference weights on the shared third-vertex red and blue
carriers, with the same registers selected for those two carriers.

The scopes are register-allocation scaffolding. Each product still
executes once under the original scale check. The result stays in the
same temporary and feeds the same narrow output. Weighting the projected
position input loads at one or two levels regressed on the same baseline.

The repair groups inline product assignments across the quad arms
that share the scale. A triangle with nine inline products stays
outside that group. The linked result was observed on one renderer.
