---
title: m2c's byte store through a pointer sum is a word store into a record's member array (Thumb)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 68-instruction GBA handler, `old_agbcc -mthumb-interwork -O2`. The target adds a constant to the base
pointer, then a scaled index, and stores a word: `adds r1, r4, #0; adds r1, #0x28; adds r1, r1, r0; ...;
str r0, [r1]`. The m2c draft spelled it `*(u8 *)(p + 0x28 + (i * 4)) = v;` (wrong width, and agbcc folds the
0x28 into the store's offset).

The source change: `((struct { u8 pad[0x28]; s32 items[1]; } *) p)->items[i] = v;`, and a low-bit set
`byte = 1 | byte` as a one-bit field (the `byte_mask_bitfield` family's form). Measured by the app's judge
from the autopilot draft with its veneer calls written indirect: draft 585, store alone 700 (worse), both 0.
Rule `thumb_indexed_word_store_record_member` (decomp-repair #4922) emits both in one child.

A clean typed rewrite (records, `u8 bit:1` flag fields, the array as a member) matched at its first compile.
`&= ~1` on a flag byte gives `movs #0xfe`; the target's `movs #2; negs` is a one-bit field set to 0.

One function; the rule was checked with an already built binary, not on other functions.
