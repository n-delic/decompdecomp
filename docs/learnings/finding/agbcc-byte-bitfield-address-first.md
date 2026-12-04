---
title: agbcc byte bitfield address first
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-04
---

A GBA game's functions (32 and 46 instructions), `old_agbcc -mthumb-interwork -O2`, saved bests at 120 with four
reordered rows: the target runs `adds r1, r3, #0; adds r1, #0x29; movs r0, #5; negs r0, r0; ldrb r2, [r1];
ands r0, r2; strb r0, [r1]`, the draft built the constant before the byte's address
(`m = (u8) (k = -5, k &= m)`, `m` a `u8` struct member).

Three spellings are each byte-identical on both (app judge, 120 -> 0): the member declared as bit-fields
(`u8 m29_lo:2; u8 m29_bit2:1; u8 m29_hi:5;` and `p->m29_bit2 = 0;`), the same store through a cast of `&m` to an
unnamed bit-field struct, and `{ u8 *b = &m; s32 k = -5; *b = (u8) (k &= *b); }`. A negated mask (`movs; negs`) on a
byte is the bit-field's sign. A flag byte set and cleared at once is two one-bit member stores (bit 7 = 1, bit 0 = 0
gave `movs r0, #0x80; ldrb; orrs; movs r1, #2; negs; ands` exactly).

Failed experiments that would otherwise be repeated: `m &= -5` and `u8 *b = &m; *b &= -5` narrow the mask to
`movs r0, #0xfb` (350). A mask written as a positive literal (`0xF7 & m`) is not this shape: it matched as written,
and rewriting it as a bit-field scored 630.

Controlled: the three spellings on two functions. decomprepair `byte_mask_bitfield` offers all three from the saved
bests.
