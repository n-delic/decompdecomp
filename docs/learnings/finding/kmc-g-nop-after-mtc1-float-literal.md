---
title: A nop after each float literal's mtc1 is a mark of KMC -g
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 332-instruction N64 drawing function loads float literals as `lui $at; ori $at; mtc1 $at,$fN` and the target has a
`nop` after nearly every `mtc1`. Without `-g` the typed C scores 1560, the differing rows being those 15 missing nops;
with `-g` added it is exact (0, the app's judge). It has no `nop` before a `mul.s`, the mark `app/debug_pairs.wants_g`
looks for.

The m2c draft needed one more change: it typed a callee's float parameter `M2C_UNK` and passed `0xC0349BA6`. Draft
2040 as saved, 480 with `-g` alone, 0 with `-g` and the parameter typed `f32` (library family
`float_argument_prototype`, one step).

One function; not a controlled compiler test.
