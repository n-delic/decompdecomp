---
title: Ring effect: inline transform helper, literal preheader constants, unsigned conversions
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -mno-check-zero-division
evidence: verified
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A 1003-instruction N64 overlay function (an effect that rebuilds a ring of five points every frame, transforms them
by a 3x3 matrix and draws them): a timer block, an element-count loop, a model branch, an init loop, a draw loop that
converts two floats to unsigned colour bytes, and the transform loop. SN GCC 2.8.1 with the unit's flags plus
`-mno-check-zero-division`: its two variable divisions (`40 / count`, `n / model->count`) are bare `divu` with no
`break 7`, so the function's own profile needs that flag (saved through `suggest` with compiler, flags and source).

The source change, and the measured result before and after (scores, the judge used):

Isolated judge with the flag; app saved best was 3595 (2995 locally), now matched (0).
- Transform loop: the three member reads into locals and three matrix-row stores, written as
  `static inline void xform(Vec3f *in, Vec3f *out, f32 *m)` and called `xform(&spA0[j], &spE0[j], sp130)`:
  1936 -> 1090 (117 -> 101 rows). GCC 2.8 expands an inline function's pointer arguments with `EXPAND_SUM`
  (integrate.c), so `&spA0[j]` stays `j*12 + frame + 0x70` and the frame base `sp+0x30` becomes the spilled invariant
  the target has. Passing a pointer local (`p = &spA0[j]; xform(p, ...)`) gave only 1501. Family
  `point_transform_helper`.
- Timer: `if (count < 15) { count++; timer = 40 / count; }` (integer division, implicit conversion) for m2c's f64
  2^32 correction.
- Counters: first branch counts in a `u32` (`for (i = 0; (f32)i < lim; i++)`), the init loop's counter is a separate
  `u32 k`; the model branch is `u = lim; n = u; if (model->count != 0) n /= (u32)model->count;` with the ternary
  `n = (n >= 3) ? 2 : n` kept (an `if` was worse). These moved the s-registers into place (1450, 20 real rows).
- Draw loop: m2c's two `if (!(lm <= e)) u = (s32)e; else u = (s32)(e - lm) | 0x80000000;` expansions are
  `sp160[0][3] = (u32)e;` / `sp160[4][3] = (u32)e;` with the 2^31 local dropped (68 -> 20 real rows). Family
  `float_unsigned_bound_conversion` (the older `float_unsigned_conversion` made no child: the bound is a local read
  from the pool, the temp `u` is reused elsewhere, and the second store sits after an unrelated statement).
- Pool: every raw `*(f32 *)0x217xxx` written as its literal (values from the ROM at `(addr | 0x80000000) - 0x7E410420`).
  Instruction-exact, but still 12300: the pool order was wrong, three 4-byte rows swapped (the judge reports "your data
  for D_00217E58 differs from the ROM"). Two constants m2c assigned above the draw loop (`b = 10.0f; t2 = 0.2f;`) had
  to be written as literals inside the loop: loop.c then hoists them in body-use order, after the compiler's own 2^31,
  and the pool comes out in the ROM's order. Both together -> 0; either alone stays 12300. Family
  `preheader_float_literal_inline`.

Failed experiments that would otherwise be repeated:

- `(spA0 + j)->x`, `p = &spA0[j]` / `q = &spE0[j]` and mixes of them for the transform: all hoist `sp+0xa0` or fold
  the offsets; only the inline helper gives the target's address arithmetic.
- for-loop forms of the model branch's outer loop, and `if` forms of its clamp: worse.
- Keeping raw `*(f32 *)ADDR` reads in the draw loop: raw reads are not loop-invariant constants, so the preheader's
  float registers (f20-f24) come out in another order; literals fix that, and then only the pool order is left.
- Inlining the third preheader constant (`cc = 5.0f`, set in the enclosing block) with the other two: the candidate no
  longer judged (no score); leave constants set outside the loop's own block alone.

What is controlled evidence and what is one function:

One function, judged by the app (matched, score 0, with the per-function flag). The `EXPAND_SUM` behaviour is from the
GCC 2.8.1 source and agrees with `inline-transform-out-pointer-stores`; the pool-order effect of literal placement is
this function only.
