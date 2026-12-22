---
title: A hand-written unsigned-to-float ladder over a loaded word is a u32 read
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`, a 151-instruction setup of a sound slot. The target has `mtc1;
cvt.d.w; bgez` and `ldc1` of 2^32 four times around two `(end - start) / time * (1 / 30.0f)` steps.

The saved best spelled each conversion out (`d = (f64) *(s32 *)(p); if (*(s32 *)(p) < 0) { d += K; } t = (f32) d;`).
The source is `u32` members converted where they are used: `((f32) s->target - (f32) s->start) / s->time * C` and
`s->value = s->start;`.

Measured with the app's judge: 1120 at the function's old profile (`-O2`), 640 with `-g`; folding only the ladders to
`(f64) *(u32 *)(p)` stays 640; folding them and dropping the temporaries is 0. A plain typed rewrite was also 0 at the
first compile. decomp-repair rule `loaded_unsigned_double_ladder_inline` makes the step from the saved best.
