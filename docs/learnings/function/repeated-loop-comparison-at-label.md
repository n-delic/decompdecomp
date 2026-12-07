---
title: Inline a repeated comparison at the loop label
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-06
---

An N64 function tests a local cursor against its limit before entering a
label-headed loop. The draft assigned that comparison to a temporary before
the label and refreshed it before the guard on the jump back. The app's
standalone judge scored the draft 15. The target uses `$v0` for both `slt`
results and their branch, while the draft uses `$a1`.

Move the comparison into the conditional after the label and remove both
assignments and the declaration. Keep the casts, field accesses and cursor
increment in place. The same judge scored the result 0, and the app recorded
an exact match at the existing compiler profile.

The byte match and register observations are from one function. The
`loop_comparison_inline` repair has a separate test on made-up C for the
rewrite and for cases where the guard could change an operand, another jump
could enter the loop or the temporary is read elsewhere.
