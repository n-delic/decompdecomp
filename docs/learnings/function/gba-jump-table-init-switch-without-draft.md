---
title: GBA jump-table initializer with no draft: write the switch from the disassembled arms
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 204-instruction object initializer under `old_agbcc -mthumb-interwork -O2`, never attempted and with no machine
draft: it stores six callbacks, clears a global, then a jump table (`mov pc, r0`) over 19 case values picks an
animation id, an init callback and two or three byte fields. The listing writes the table and the arms as `.byte`
rows, so read them by disassembling the target bytes as Thumb (capstone) and following the table's words. Each arm
loads its literals from a pool between the arms. The end is `obj->handle = sub_0801BDEC(anim, 0x03004B20);` then
`if (init) init(obj);` (`cmp r5, #0; beq; bl` to the `_call_via_r5` veneer: write it as an indirect call).

The source change, and the measured result before and after (scores, the judge used):

- Write every case in full (`anim = K; init = f; arg0->b4 = ..; obj->b2B = arg0->b5 = ..;`), in case order, and
  `default: anim = 0; init = 0;`. Don't write the shared tails the target has: the compiler cross-jumps them.
  A second local `Obj *obj = arg0;` holds the copy the `0x2B` stores go through (`adds r3, r4, #0`).
- App judge, first compile with `s32 anim`: 60 (only `adds r0, r2, #0` and `ldr r1, =0x03004B20` swapped).
- `s16 anim` (found by `prove_chain.py`, family `constant_local_narrow`): 0. A `static inline` helper that takes the
  id and stores the handle is also 0.

Failed experiments that would otherwise be repeated:

`(u32) anim` at the call and an unprototyped `sub_0801BDEC()` both stay at 60.

What is controlled evidence and what is one function:

One function. Other initializers in the same game have the same shape (callbacks, then a jump table over the kind).
