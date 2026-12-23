---
title: A longest-vector loop whose m2c draft keeps the sqrtf NaN retry and misses a frame word pair (KMC GCC 2.7.2 -O2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 49-instruction leaf-like loop returning the longest of `count` 3-float vectors, built
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The m2c draft was saved at 2296 under `-O2` without `-g`.

The source change: a typed `for (i = 0; i < count; i++)` over `v[i].x/y/z`, a plain `sqrtf` (the compiler emits the NaN
retry `jal` itself, and the judge links that call to the game's routine, so no rename is needed) and the test
`if ((i == 0) | (max < len))`. Judged 470 under the old profile, 0 with `-g` (app's judge, applied for this function).

`prove_chain.py --families all --combine 8` from the draft under `-g` also reaches 0: `sqrtf_nan_fallback`,
`store_flag_compare_inline`, `ido_same_line_block_collapse`, then `unused_frame_padding`. That last step pads the 8
frame bytes the game's `for` loop keeps, so the typed loop is the faithful form.

Failed: `-fno-strength-reduce` (the `for` then indexes with shifts, 1025). `asm("name")` labels are refused by the judge.
Renaming the game's square root to `sqrtf` was rejected: two matched functions redeclare it as `int`.

One function; the cause of the 8 frame bytes per `for` loop is a hypothesis recorded elsewhere.
