---
title: a handle resolve behind two seeded inline getters, and a bit toggle stored constant-first with a shared one
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 74-instruction GBA object state, `old_agbcc -mthumb-interwork -O2`: resolve a global `u16` heap handle, set an
animation on the argument, call a helper, clear a flag bit, toggle another (`movs r1, #0; adds r3, r4, #0; adds r3,
#0x28; ldrb r5, [r3]; lsls r0, r5, #0x1c; cmp r0, #0; blt; movs r1, #1; movs r2, #1; lsls r1, r1, #3; movs r0, #9;
rsbs; ands r0, r5; orrs r0, r1; strb r0, [r3]`), then set more bits. The resolve ends `adds r1, r1, r0;
adds r0, r1, #0; adds r4, r0, #0`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. A typed rewrite scored 1275.

- The toggle's test as `u32 b = byte; if (!(b << 0x1C >> 0x1F)) v = 1;` keeps the branch (see
  gba-clear-bit-test-shift-keeps-branch).
- The resolve takes the handle's and the base's addresses, reads the base in `do {} while (0)` and has the dead bit 16
  test; two inline getters wrap it, each `Ent *r = 0; r = inner(); return r;`. These give both copies (630 -> 410).
- `do { e->flip = v; } while (0);` 410 -> 45, more one-shot loops on the next stores 45 -> 15.
- The store written as bytes, `one = 1; k = v & one; k <<= 3; n = -9; n &= b; n |= k;`, and the later bit set as
  `byte |= one`: 15 -> 40, then `prove_chain` (`loop_weight_scope` on the byte read) 40 -> 0.

Failed experiments that would otherwise be repeated:

A 1-bit bit-field test gives `movs #8; ands`; `(s32)(b << 28) >= 0` becomes `mvns; lsrs`. With the bit-field store the
result of `ands` lands in the byte's register (15) for every spelling of the test and of `v`. The staged store without
`& one` scored 380: nothing loads the 1 early. `prove_chain --families all` found nothing from 1450, 15 or 45.

What is controlled evidence and what is one function:

One function. The dead test, the seeds, the `one` local and the one-shot loops are scaffolding. Repair request
1798039182-b9d0.
