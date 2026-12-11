---
title: Asymmetric one-shot scopes can order double multiplier registers
kind: finding
compiler: SN64 GCC 2.7.2 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

An N64 renderer kept two double multipliers and a float angle multiplier live
through the same outer loop. The original saves and loads used f24, f26, and
f28 for these values in that order. The C used one-shot scopes to adjust the
register allocator's weighting of the two genuine double product assignments.
Both products retained their evaluation order and precision.

```c
double scaled, adjusted;
do {
    do {
        scaled = (double)entry->value * gain;
    } while (0);
} while (0);
do {
    adjusted = scaled * zoom;
} while (0);
```

With one scope around each product, the allocator reported 12 references for
each double. The multiplier with live length 683 received f24 and the one
with length 684 received f26. A second scope around the first product raised
its reference count to 15 and placed it in f24. The other double retained f26,
and the float with 18 references and 688 live instructions retained f28.
Giving both products two scopes raised both doubles to 15 references and
restored the earlier f24/f26 assignment.

The app's isolated ROM judge measured 255 to 215 with
`sn-n64-272-0001-as0004` and 4145 to 4115 with `sn-n64-272-0001`, using the
same flags on normalized C. The alternate output retained every instruction
position and left 43 register differences elsewhere. The scope depths are
compiler-matching scaffolding. The printed priority column alone did
not predict the ranking between the single- and double-precision pseudos.
