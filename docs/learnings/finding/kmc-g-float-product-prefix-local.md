---
title: KMC -g: stage a float product's first factor in a local and convert both call arguments inline
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an N64 boat-racing game's sound update
(79 instructions), gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g. One call takes
`(s32) ((400.0f - sqrt(d)) * 0.0025f * 119.85f)` and a float field times 230.0f converted to a byte. The only
differing row was a nop between a pointer load and a `mul.s`.

The source change, and the measured result before and after (scores, the judge used): `f32 p = (400.0f - f(d)) *
0.0025f;` in the block, with `(s32) (p * 119.85f)` and `(u8) (obj->v * 230.0f)` written in the call: 100 -> 0 (app
judge). Rule `float_product_prefix_staged_arguments` in decomp-repair.

Failed experiments that would otherwise be repeated: line breaks in the call, a typed struct for the pointer, the whole
expression in one integer local, and the staged product with the integer result still in a local all stay at 100.

What is controlled evidence and what is one function: one function.
