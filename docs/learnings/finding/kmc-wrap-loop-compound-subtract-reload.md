---
title: A frame-wrap loop reloads the length's pointer when written `X -= Y - 1` (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 103-instruction object constructor (func_801B6410 of a racing game) ends by wrapping a frame number into an
animation's length. The target tests at a shared tail (`sw X; lhu count; sltu; beqz`), loads the length's pointer on
both paths into it, and in the body computes `X + 1 - count` with the count the test loaded.

The source is `X = init; while (X >= *p->anim) { X -= *p->anim - 1; }`: GCC copies the test to the entry, computes
the compound subtract with the value it already holds, and cross-jumps the two store-and-compare tails. Exact (600 -> 0
with only this change, under -g, which the nine nearest matched neighbours use; 880 under the project default).
`frame = X + 1; X = frame - *p->anim;` in the `while` body is exact too.

Failed: m2c's `for (;;) { X = v; t = *p->anim; if (v < t) break; v = X + 1 - t; }` (600; 100 with the subtraction
split into `v = X + 1; v -= t;`, one reload short); `while (X >= *p->anim) X = X + 1 - *p->anim;` (885, GCC folds the
subtract to `count - 1` first, so the tails differ).

The decomp-repair rule `wrap_subtract_while_compound` writes it from m2c's form. One function.
