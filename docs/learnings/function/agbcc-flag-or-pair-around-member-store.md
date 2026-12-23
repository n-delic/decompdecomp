---
title: agbcc flag or pair around member store
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 36-instruction GBA callback (`old_agbcc -mthumb-interwork -O2`) ending `movs r0, #4; ldrb r1, [r4]; orrs r0, r1; movs r1, #0; str r1, [r4, #0x20]; movs r1, #8; orrs r0, r1; strb r0, [r4]`.

The source sets two flag bits with a member store between them, as bit-fields (`obj->b2 = 1; obj->m20 = 0; obj->b3 = 1;`). m2c writes it as the store followed by `f = (u8) (4 | f | 8);`. Also: the byte test `lsls r0, r0, #0x1f` is `(p->mD8 << 31) == 0`, and the draft's call had an extra argument and an inserted `f32` filler parameter; the matched sibling callback gave the callee's real list.

Judged, from the draft: call and filler parameter fixed 950; parameter copies dropped and the ROM table typed `u8[]` 1265; rule `or_pair_split_around_member_store` (decomp-repair #4930) 70; `byte_mask_bitfield` 0.

Failed: plain `|=` around the store is 70 (two register and two order rows); bit-fields on the draft that keeps the parameter copies is 1550.

The rule's splits are value-preserving; the scores are one function.
