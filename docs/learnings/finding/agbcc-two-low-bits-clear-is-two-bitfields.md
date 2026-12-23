---
title: A two-bit low clear of a byte is two bit-field stores (old_agbcc)
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA game's 58-instruction hand-over between two objects, `old_agbcc -mthumb-interwork -O2`. The target ends a
flag byte's updates with `movs r0, #2; negs; ldrb; ands r0, r2; ands r0, r3; strb`, `r3` still holding the -3 an
earlier one-bit clear of another byte built (`movs r3, #3; negs r3, r3; adds r0, r3, #0`). The m2c draft wrote
`f = (u8) (-2 & f & ~2);`, which narrows to `movs r0, #0xfc`.

From the faithful draft (app judge 2125): every one-bit clear of the function written as a bit-field store, the chain
as two of them (`bit0 = 0; bit1 = 0;`), scored 60; the last two rows were a far byte store (`p->m23 = v`, not an
offset cast), 0. Each group of clears alone scored 1500 to 2125. A `0xF7 & f` clear of another byte in the same
function stayed a plain mask.

Failed experiments that would otherwise be repeated: `prove_chain --families all` from the draft stops at 925 with
the app's pinned library (0.6.716). Repairs: `rule:thumb_byte_two_low_bits_clear` (decomp-repair #4953), then
`byte_mask_bitfield` and `rule:thumb_far_byte_store_member` on decomprepair main give 2125 -> 1500 -> 60 -> 0.

One function: the chain form. The one-bit clears as bit-fields are recorded on others
(`agbcc-byte-bitfield-address-first`).
