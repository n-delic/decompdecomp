---
title: A counter's literal test written unsigned gives a sltu pointer compare in a signed loop (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 167-instruction N64 loop, `for (j = 0; j < n; j++)` over a row of floats, with `flag != 0 && j < 1` inside.
The target compares `sltu $v1, $s0, $s4` (cursor against the row's second element) while the loop test is `slt`.

`j < 1` gave `slt` there (judge 200); `j < 1U` or `(u32) j < 1` gave 0. The counter stays `s32`, so the loop
test stays signed. One function; rule `counter_literal_bound_unsigned` in decomp-repair.
