---
title: Dead float stores 8 bytes apart in a midpoint distance are stack vectors' x and z (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 47-instruction N64 function: the distance between the midpoints of two pairs of 2D points held in a record.
The target stores six floats to `$sp` 0x10, 0x18, 0x20, 0x28, 0x30, 0x38 and never loads them (frame 0x48), and has
the `-g` nop before each `mul.s`. `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft held the six values in plain `f32` locals and wrote the `sqrtf` NaN fallback by hand (1649; 1274 at `-g3`
without the fallback). Three 3-float records (both midpoints and their difference), `x` and `z` written and `y` never
touched, and `return sqrtf(...)`: exact (app judge 0). Aggregate locals take 16-byte slots, so `x` and `z` land 8
apart. decomp-repair: `float_difference_pair_stack_vector` (second site) then `sqrtf_nan_fallback`.

Failed experiments that would otherwise be repeated:

The records with the hand-written fallback kept: 1326. Without `-g`: 510.

What is controlled evidence and what is one function:

One function. The same compiler's 2D difference case is the rule's first site.
