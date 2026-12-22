---
title: A closing zero store split from its record copy by a fence goes last (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-22
---

A 46-instruction N64 transform composition (`-G0 -mips3 -mgp32 -mfp32 -O2`). The saved best (score 60) ended
`...; a = x; } while (0); c = 0; b = y;`, with `sw $zero` a row early. The target's order (`swc1` 0x60, `sw $zero`
0x68, `swc1` 0x64 in the return's slot) is what the fields in order (`a = x; b = y; c = 0;`) compile to.

Measured with the app's judge: the last fenced store moved out alone 60 (no change), the two stores swapped alone
120, both together 0. Writing the whole function as the matched look-alike beside it (a struct of `f32[3]` rows and a
`for` loop) was also 0 on the first try.

The rewrite is decomp-repair `fence_tail_store_zero_swap`. One function is the evidence.
