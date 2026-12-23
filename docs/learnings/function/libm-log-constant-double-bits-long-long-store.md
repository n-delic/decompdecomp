---
title: libm log constant double bits long long store
kind: function
compiler: gcc-2.7.2-kmc -O1
evidence: observation
date: 2026-12-23
---

A libm natural log (58 instructions, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O1`, the level of its libm
neighbours; saved best 2420 under -O2, built on an unset float local).

The source change, judged by fast_judge and the app: a plain typed rewrite at -O1 (early returns, one `f64 y` and an
`int` exponent) scored 175 with minus infinity written as `((s32 *) &y)[0] = 0xFFF00000; ((s32 *) &y)[1] = 0;`.
`*(long long *) &y = 0xFFF0000000000000LL;` is exact: the target builds both halves in `$v0:$v1` before storing.

Failed: a union with `s32 w[2]` or `long long` beside the `f64` (1072 and 812): the union takes no stack slot of its
own at the target's offset, so the frame is 8 bytes short.

One function; the rewrite is decomp-repair `constant_word_pair_long_long_store` (#5080), and the m2c `unset_f1` it
also needed is `split_double_zero_unset`.
