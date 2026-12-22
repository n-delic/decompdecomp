---
title: m2c drops andi after u32 conversion
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 30-instruction table lookup whose index is `(u32) (x * K) & 3`. The inline float-to-unsigned conversion ends
`or $v1, $v1, $v0; andi $v0, $v1, 0x3`, with the same `andi` in the other arm's `j` slot. The m2c draft keeps the
`(u32)` cast and drops the mask, so the target's `andi` has no counterpart (`sll $v0, $v1, 2` where the target masks).

Putting `& 3` back on the cast: draft 715 -> 260 under `-O2`, and 305 -> 0 with `-g` added, judged by the app.
The decomp-repair rule `u32_conversion_result_mask` reads the mask from the target.

One function; the same draft loss on other masks or conversions is not tested.
