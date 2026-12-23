---
title: m2c's u32 halves around __floatdisf are a (f32) cast of a u64 difference
kind: function
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an 81-instruction N64 frame-timing routine,
KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The draft held the elapsed time and a stored period as u32 `hi`/`lo`
pairs and wrote the inline u64 to float conversion out as `__cmpdi2` / `__floatdisf` calls.

The source change, and the measured result before and after (scores, the judge used): `(f32) (osGetTime() - *(u64 *) &start)
/ (f32) *(u64 *) &period * (f32) height`, casts doing the whole ladder. Saved best 2775 (2495 under -g) -> 0 with the app's
judge. The level matters too: the neighbours were built with -g. decomp-repair `u64_to_double_fold` (two added sites)
reaches 0 from that best.

Failed experiments that would otherwise be repeated: none; the plain casts were the first compile.

What is controlled evidence and what is one function: one function.
