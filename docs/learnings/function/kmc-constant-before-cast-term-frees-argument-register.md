---
title: an integer constant written before a float-conversion term frees the outgoing argument register (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 animation update (107 instructions) built with `-O2 -g`, ending in a call whose second argument is
`id * 0x13A0 + 0xB287 + (s32)(table[i] * 1024.0f)`. With the flags right, the only rows left were two pointer-sized
locals exchanged between `$a1` and `$a2`.

The source change, and the measured result before and after (scores, the judge used):

Written `id * 0x13A0 + ((s32)(..) + 0xB287)`, the product's temporary takes `$a1` (the argument's register) and pushes
the record pointer to `$a2`: 290. Written `id * 0x13A0 + 0xB287 + (s32)(..)`: 0 on the app's judge. The instructions
for the sum are the same either way (`addu a, t, K; addu a, product, a`), because GCC folds `(A + K) + B` into
`A + (B + K)`. Rule: decomp-repair `integer_sum_constant_before_cast_term`.

Failed experiments that would otherwise be repeated:

Declaration order, `register`, dropping the `gOrbitSpeed` local, members for the array: all 290. Reusing the speed
local for the id: 485. The constant-last form with the sum first (`(s32)(..) + 0xB287 + id * 0x13A0`): 2150.

What is controlled evidence and what is one function:

One function.
