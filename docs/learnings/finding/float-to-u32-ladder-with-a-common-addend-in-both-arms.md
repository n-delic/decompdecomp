---
title: float to u32 ladder with a common addend in both arms
kind: finding
compiler: KMC GCC 2.7.2
evidence: observation
date: 2026-12-22
---

A 68-instruction N64 sound timer (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`). m2c writes the float to `u32`
conversion as two arms and, because an addition follows the conversion, leaves it in both:
`if (f < 2147483648.0f) { v = (s32) f + 0xD2; } else { v = ((s32) (f - 2147483648.0f) | 0x80000000) + 0xD2; }`.
The bare-conversion families offer no child for that. The source was `v = (u32) f + 0xD2;`.

Measured with the app's judge: the m2c form is 720 under `-g` (520 without), `(u32) f + 0xD2` is 0 under `-g` and
560 without, so the profile and the cast are both needed. decomp-repair rule `float_unsigned_arms_common_addend`
writes the cast (720 -> 0).

Do not flip the m2c condition to lower the score: a saved best had the arms exchanged (`2147483648.0f <= f` keeping
the plain cast), which scored 520 under `-g` but computes the wrong value.

One function: the rule's mirrored (`>=`) orientation was checked only on a homemade input.
