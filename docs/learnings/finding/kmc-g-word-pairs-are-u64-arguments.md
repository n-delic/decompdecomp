---
title: two word globals and two zeros passed to a call are two 64-bit arguments
kind: finding
compiler: KMC GCC 2.7.2 -g
evidence: observation
date: 2026-12-22
---

A 22-instruction N64 function with two calls of libgcc's 64-bit compare, built with `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.
The draft passed two adjacent word globals and two zeros, `f(HI, LO, 0, 0)`.

The source change: two 64-bit arguments, `f(*(s64 *) &HI, 0)` with an `s64, s64` prototype (or, under a split
prototype, `((s32 (*)()) f)(*(u64 *) &HI, (u64) 0)`). With `-g` added and the draft's `do { } while (0)` removed, the
judge went to 0; the split form under `-g` loads the arguments after the frame is made (1425).

Failed: `f(*(u64 *) &HI, 0, 0)` under `-g` (1425); the 64-bit form without `-g` (320); keeping the `do { } while (0)`
fence (120).

One function; decomp-repair's `word_pair_u64_argument` rule writes the cast form (#4737).
