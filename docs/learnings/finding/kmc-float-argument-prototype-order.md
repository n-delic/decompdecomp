---
title: A float constant argument loaded before the pointer means the parameter is f32 (KMC GCC 2.7.2)
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an N64 effect spawner, KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target loads `lui $a1, 0x3f80` before `addiu $a0, $sp, 0x18` for a call that
stores two words into a float pair.

The source change, and the measured result before and after (scores, the judge used): with the callee declared
`(s32 *, s32, s32)` and `0x3F800000` passed, three rows were out of order (260, the app's judge). Declared
`(f32 *, f32, f32)` with `1.0f, 0.0f` it was 0. The callee's own body written with `f32` parameters also judges 0.

Failed experiments that would otherwise be repeated: none beyond the integer prototype.

What is controlled evidence and what is one function: the two prototypes are a controlled comparison on one function.
