---
title: agbcc halfword state field reread
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 54-instruction GBA state callback (`old_agbcc -mthumb-interwork -O2`) that loads a `u16` field, copies it
(`ldrh r3; adds r0, r3, #0`) and branches three ways: `> 1` (then tests bit 1), `== 1`, else. The last arm ends
`movs r0, #4; ldrb r1, [r2]; orrs; movs r1, #0; str r1, [r2, #0x20]; movs r1, #8; orrs; strb`.

The source reads the field at each use (`if (obj->state > 1) { if (obj->state & 2) ..` / `else if (obj->state == 1)`),
keeps a second pointer (`Obj *self = obj;`, used by the last arm) and sets two one-bit fields around the member
store (`self->b2 = 1; self->m20 = 0; self->b3 = 1;`).

Measured with the app's judge, typed rewrite: a `u16`/`u32`/`s32` local holding the field 445 to 645 (the register
copy is missing); the field read at each use 0. A `u32` local copied into a `u16` one gives 80.

From the m2c draft with its one-shot fences dropped: the record view, then rule
`or_pair_split_around_member_store` (its store-after-the-byte site, decomp-repair #4958), then library families
reach 0 without the hand edit; without the site the chain stops at 1000. With the fences left in, no chain was found.

Scores are one function; the rule's split is value-preserving.
