---
title: A nop after mtc1 before the returned pointer copy can be -g, not a fence (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 7-instruction leaf that zeroes a three-float vector and returns its argument: `mtc1 $zero,$f0; nop;
move $v0,$a0; swc1 $f0,8($v0); ...`. `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, with and without `-g`.

Measured with the app's judge (score, without `-g` -> with `-g`):

- body in `do { } while (0)`: 60 -> 60 (the fence gives the `nop`, but `move $v0,$a0` comes first);
- plain `f32 z = 0.0f; a[2] = z; a[1] = z; a[0] = z; return a;`: 100 -> 0.

Neither change helps alone. The nearest matched neighbours used `-g`, so judge the fence-free C under their flags.

Failed under the own flags (all 100 or worse): a `void *` parameter with a typed local copy in either declaration
order, a record type, chained `v[2] = v[1] = v[0] = 0.0f` (120).

Evidence: controlled trials on one function.
