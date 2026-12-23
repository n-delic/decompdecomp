---
title: agbcc loader base in bound local and shifted bank
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a GBA background loader that passes its
arguments to a tile loader and, for one tile set, adds palette bank 8 to every entry of a screen block; old_agbcc
-mthumb-interwork -O2. The saved best (volatile I/O registers, literal addresses) judged 395.

The source change, and the measured result before and after (scores, the judge used), app judge, one chain:
- `map[i] += 0x8000;` as `s32 bank = 8;` before the loop and `map[i] += bank << 12;` (the target's
  `movs r0, #8; lsls r4, r0, #0xc`, not `movs #0x80; lsls #8`): 395 -> 285.
- `map = (u16 *)(E + 0x06000000);` with the base carried by the loop's still-unset bound,
  `base = E; size = 0x06000000; map = (u16 *)(base + size);` (base in r3, as the target): 285 -> 275.
- `((u32 *)0x08022954)[i]` as `extern u32 D_08022954[]; D_08022954[i]`: 275 -> 200 (1430 from the 395 source
  alone).
- the table index in its own local, `n = *REG >> 14; size = D_08022954[n];`: 200 -> 0.
decomp-repair rules `thumb_loop_palette_shift_local`, `thumb_base_address_in_bound_local`,
`thumb_rom_word_table_literal_array`, `thumb_table_index_block_local` (#4886).

Failed experiments that would otherwise be repeated: a `u16 pal : 4` bit-field record adds mask instructions
(2050); `bank` declared inside the loop body folds to 0x8000 (585); `*map++` (455); removing `volatile` (1600);
`size = 0x06000000` before the shift (420).

What is controlled evidence and what is one function: one function; the reason the constant takes the bound's
register is a hypothesis.
