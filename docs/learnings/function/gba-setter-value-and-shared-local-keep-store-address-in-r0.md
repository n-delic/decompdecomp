---
title: a local shared with a later index keeps a handle store address in r0 (old_agbcc, 1980 -> 0)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 292-instruction GBA object initializer with a `mov pc, r0` jump table and no machine draft, `old_agbcc
-mthumb-interwork -O2`. One arm resolves a `u16` handle and stores a word at +0x80:
`adds r0, r0, r1; adds r0, #0x80; ldr r1, [r7, #0x10]; str r1, [r0]`.

The source change, and the measured result before and after (scores, the judge used):

`((T *)resolve(h))->f80 = obj->f10;` gives `adds r1, r0, #0; adds r1, #0x80` and the value in r0 (1980). A
function-scope `s32 v` assigned `v = obj->f10` for the store and later `v = obj->kind_byte` for a table index is
exact. The same local used only for the store stays 1980. The resolve helper keeps a dead
`if ((u16)(u32)p & 0x10000) p = 0;` after the halfword load (10 without it).
A two-argument range helper must take its random call through a second inline (`Rand(hi - lo) + lo`), so the
range is computed before the seed call.

Failed experiments that would otherwise be repeated:

Struct copies, `p += 0x80`, casts of the value and address locals all keep the extra register copy; a setter taking
the value as a parameter loads it before the address (60). Queued as repair request 1798027812-56e5.

What is controlled evidence and what is one function: one function, accepted by the app's judge.
