---
title: gba flag byte staged in handle result local
kind: function
compiler: old_agbcc
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A GBA object method (62 instructions, `old_agbcc -mthumb-interwork -O2`): two heap handles resolved through the base at
`0x03000000` (`ldrh; adds`), then `if (flags & 1 && other != a && b->f8 != obj->f54)` calls a function and stores
through `obj`. The target copies the second handle's result (`adds r1, r0, #0`), loads the flag byte into r0, tests it
with `lsls r0, r0, #0x1f` and computes the member address `adds r5, r1, #0; adds r5, #0xf8` only after the tests. Saved
best 500.

The source change, and the measured result before and after (scores, the judge used):

- Copy the handle result into the pointer, stage the flag byte in the result's own local and test it as a shift:
  `p = (char *)v; v = *(u8 *)(obj + 0x29); if ((v << 31) && .. *(s32 *)(p + 0xF8) ..)` in place of
  `p = (char *)(v + 0xF8); if ((*(u8 *)(obj + 0x29) & 1) && .. *p ..)`. 500 -> 20 (app judge).
- Split each resolve with a dead bit 16 test: `v = *(u16 *)v; if (v & 0x10000) v = 0; v += base;` in place of
  `v = *(u16 *)v + base;` (the offset loads into v's own register). 20 -> 0; 500 -> 480 alone.

Library rules: `thumb_flag_byte_staged_in_result_local` and `thumb_handle_resolve_bit16_guard`'s integer site
(decomp-repair #4906).

Failed experiments that would otherwise be repeated:

- Inline resolve helpers of several shapes, struct field types, `do {} while (0)` around the second resolve: the pointer
  copy is coalesced with the result (905 to 3225).
- A `u8 f:1` bit-field test compiles to `movs; ands` here, not the target's `lsls`; `& 1` likewise. `x << 31` or a
  `u32` one-bit field gives the shift.
- Every library family on the saved best (407 children, also with `--combine 10`): none improved.

What is controlled evidence and what is one function:

One function. The dead guard is scaffolding: it is always false for a u16 offset.
