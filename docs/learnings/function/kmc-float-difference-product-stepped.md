---
title: kmc float difference product stepped
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
An N64 function (54 instructions, KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g): a switch over an axis, each arm
two products of float differences, then `return 1.0f / (a - b);` after it (the `default` jumps into that `sub.s`).

The source change, and the measured result before and after (scores, the judge used):
`a = (p - q) * (r - s);` written `a = p - q; a *= r - s;`, at all six sites: 2500 -> 0 on the app's judge
(100 without -g: one `nop` before the last `mul.s`). decomp-repair rule `float_product_compound_stage`.

Failed experiments that would otherwise be repeated:
All four differences as their own locals then two compound multiplies: 260. Only three sites stepped: 160.
One `d = x * y - z * w;` per arm, returned after the switch: 4150 (the default then skips the `sub.s`).

What is controlled evidence and what is one function: one function.
