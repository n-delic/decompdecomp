---
title: a flag bit cleared through a halfword pointer is a bit-field store
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 28-instruction GBA function: resolve a handle to a pointer, call a function, store 0 to a global, then clear bit 0 of
the byte at the pointer. The target ends `movs r0, #0; str r0, [r1]; subs r0, #2; ldrb r1, [r4]; ands r0, r1; strb`:
the mask -2 is derived from the stored 0. m2c wrote `*p = (u8) (-2 & *p);` with `u16 *p` (`movs r0, #0xfe; strh`).

The source change, and the measured result before and after (scores, the judge used):

The app's judge (old_agbcc): 400 as drafted; `*(u8 *)p &= -2;` 200 (the byte access, mask still loaded as a byte);
`((struct { u8 a : 1; } *) p)->a = 0;` 0. The second step is `byte_mask_bitfield`, the first
`arm_narrowed_rmw_byte_store` (its mask had to be allowed to be negative: decomp-repair #4866).

Failed experiments that would otherwise be repeated:

`*var &= ~1` on the u16 pointer: 800. `&= 0xFE`, `&= ~1` and `-2 & x` through `u8 *`: all 200.

What is controlled evidence and what is one function:

One function.
