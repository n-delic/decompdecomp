---
title: gba fixed work-RAM record needs its symbol and one-bit fields
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 50-instruction GBA sound-channel setter writing a record at a fixed work-RAM address: in each arm of `if (x < 0)`
the target reloads `ldr r1, =0x03003E30`, and clears a flag with `movs r0, #2; negs r0, r0; ldrb r4, [r1, #4];
ands r0, r4`. m2c writes `M2C_FIELD((void *)0x03003E30, u8 *, 4) = (u8) (-2 & M2C_FIELD(...));`.

The source change, and the measured result before and after (scores, the judge used):

Write the record through its symbol (`extern struct R D_03003E30;`, or a padded struct cast of `&D_03003E30` at each
access) and the flags as `u8 f:1` members (`D_03003E30.negX = 1;`). The app's judge: raw m2c draft 3980, the clean
rewrite 0. Library rule `thumb_fixed_record_symbol_bitfields` makes the same rewrite from the m2c draft.

Failed experiments that would otherwise be repeated:

Symbol with plain `flags |= 1; flags &= ~1;` 1070; bit-fields on the literal address 1675; `prove_chain --families
all` from the raw draft stopped at 345 (`byte_mask_bitfield` casts `&D.flags`, which forms the address and scores
1240-2080).

What is controlled evidence and what is one function:

One function, plus the four controlled variants above.
