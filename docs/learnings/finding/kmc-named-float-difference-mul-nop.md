---
title: a -g multiply nop between `sub.s` and `mul.s` can need the difference named in its own local (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-23
families: temporary_hoist_block
---

What the function (or case) looked like and the exact compiler and flags:

A 137-instruction N64 function ending a float interpolation `(b - a) * (1.0f - t) + a`, `a` and `b` members read
through two pointers. Every instruction was right under `-g` except the `nop` in `sub.s; nop; mul.s` (score 100).

The source change, and the measured result before and after (scores, the judge used):

`d = right->h - left->h;` on its own line, then `out = d * (1.0f - t) + left->h;`: 100 -> 0 (app judge).

Failed experiments that would otherwise be repeated:

With the expression whole, no line layout helped: a break before or after the `*`, or the whole body on one line with
one break anywhere (all 100). Other names did not do it: `u = 1.0f - t` 140, `u` and `d` together 40 or 45,
`b = left->h` and `d` together 60.

What is controlled evidence and what is one function:

Controlled: the variants above on one source. One function.
