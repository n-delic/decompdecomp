---
title: a byte masked in place in its own local takes the first register
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 14-instruction N64 queue append, `Q[n] = T[arg0]; n++;`. Only registers differed: the target loads the byte into
`v0` and builds the store address in `v1`.

The source change, and the measured result before and after (scores, the judge used):

`s32 c = T[arg0]; c &= 0xFF; Q[n] = c; n++;`: 45 -> 0, the exact judge. The mask costs no instruction, because combine
folds it into the `lbu`, but the local then has more references and local-alloc serves it before the address.

Failed experiments that would otherwise be repeated:

About 1,370 generated spellings without the in-place mask stop at 45: pointer and index locals, statement orders,
local types from `s8` to `s32`, inline `put`/`get` helpers.

What is controlled evidence and what is one function:

One function. The original was probably not written with the redundant mask; it shows what the allocator needs, not the
source. decomp-repair rule `stored_byte_masked_local`.
