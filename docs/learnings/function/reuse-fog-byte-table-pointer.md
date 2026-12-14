---
title: Reusing the fog byte-table pointer across four samples
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

Two native quad arms of an N64 renderer each looked up four fog bytes.
Keeping the same byte-table pointer from the first lookup through the
other three lowered the live byte-judge score from 61,360 to 61,295 on
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The pointer is
assigned after the first depth index is calculated. No call, table
pointer write, or cursor publication separates the four samples.

Loading the fog limit earlier without changing when it was compared tied
at 61,360. Moving the comparison itself into the preceding decode phase
regressed. Keeping the pointer across samples changed the generated code
while preserving the order of the depth calculations.
