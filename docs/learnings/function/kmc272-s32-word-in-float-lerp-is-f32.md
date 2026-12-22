---
title: An s32 word in m2c's float lerp is an f32 element (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 37-instruction N64 leaf, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`: a linear interpolation over three float
arrays, `t = (x - lo) / (hi - lo)` (guarded against a zero span), then `out[i] = a[i] + (b[i] - a[i]) * t` for an `s16`
count. m2c typed the three pointer parameters `s32` and, with nothing to say otherwise, read `b[i]` as
`*(s32 *)(i4 + arg1)` and stored `out[i]` as `*(s32 *)(i4 + arg6)`. The saved best (the m2c draft, 585) therefore had a
`cvt.s.w` after the load and a `trunc.w.s` before the store, where the target loads with `lwc1`, stores with `swc1` and
converts nothing.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (`fast_judge.py`, then `compile_and_diff`):
- both `*(s32 *)` accesses written `*(f32 *)`: 585 -> 395 (either one alone 490);
- m2c's load temporary for `a[i]` read in place, `local_index_inline`: 395 -> 10;
- the sum's operands turned round, `(b - a) * t + a`, `arithmetic_operand_order`: 10 -> 0.
The clean form `void f(f32 *a, f32 *b, s16 n, f32 lo, f32 hi, f32 x, f32 *out)` with
`for (i = 0; i < n; i++) out[i] = (b[i] - a[i]) * t + a[i];` was exact at once; `a[i] + (b[i] - a[i]) * t` is 20
(`add.s` operands and the two address sums' registers exchanged).

The width step was the permuter's gap: neither the pinned library nor decomp-repair 0.6.1130 (modules, and all 466
rules run with `--only`) offered a child below 585. decomp-repair rule `float_word_access_type` (#4195) now offers it;
the other two steps were already families.

Failed experiments that would otherwise be repeated:

- The add's operands swapped while keeping m2c's temporaries (`temp_fv0 + temp_fv1`): 385 with the `f32` widths, 720
  without them. The load order (b before a) comes only with `a[i]` re-read inside the expression.

What is controlled evidence and what is one function:

One function. The rule's guards (no `cvt.s.w` in the target for a read, no `trunc.w.s`/`cvt.w.s` for a store, the other
operand an m2c float temporary, an `f32` read or a float literal) were checked to give no child on the matched source,
on an integer partner with an `(s32)` cast on the store, and on a read when the target listing converts.
