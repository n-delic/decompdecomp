---
title: a float quotient held in the local before the last factor (KMC GCC 2.7.2, -g)
kind: function
compiler: KMC GCC 2.7.2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
a 136-instruction N64 contact-sound routine, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. Two sibling arms each pass
`(s32) (((a * (f32) G) / 10.0f) * 300.0f)` to a call; m2c folded it into the call in one arm and kept it in a float
local in the other. The target divides into the divisor's register and multiplies into the factor's
(`div.s $f2, $f0, $f2; ...; mul.s $f0, $f2, $f0`).

The source change, and the measured result before and after (scores, the judge used):
in both arms, `v = (a * (f32) G) / 10.0f; f((s32) (v * 300.0f), ..);`. m2c's draft scored 490 under `-O2`; the same
text with `-g` 30; the change under `-g` 0 (the app's judge). The change without `-g` scores 460, so both are needed.
decomp-repair rule `float_quotient_held_before_final_factor`.

Failed experiments that would otherwise be repeated:
under `-g`: the change in the second arm only 30, the first only 855; the whole product in the local then used 50;
`v /= 10.0f` then `v * 300.0f` 30; a second local for the quotient 30; operand swaps and dropped casts compile alike.

What is controlled evidence and what is one function:
one function.
