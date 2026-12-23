---
title: A GBA tile map palette stamp: symbol table, named index and subscript loop (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function looked like: a 38-instruction GBA routine reads a background control register, takes its screen
block address and size class, looks the tile count up in a ROM word table, and adds a palette number to the top four
bits of every map entry. `old_agbcc -mthumb-interwork -O2`, the project's flags.

The source that matched (app judge, 0):

```c
extern u32 D_08022954[];
void f(u32 bg, u32 pal) {
    vu16 *reg = (vu16 *)(0x04000008 + bg * 2);
    u16 *dst = (u16 *)(((*reg & 0x1F00) << 3) + 0x06000000);
    u32 n = *reg >> 14;
    u32 size = D_08022954[n];
    u32 i;
    for (i = 0; i < size; i++)
        dst[i] += pal << 12;
}
```

The saved draft (2115) was not the same program: it read the 16-bit register as a word and stepped a `u16 *` by two
elements a pass. From a typed rewrite with the table as a literal address (425):

- the table as a symbol, `D_08022954[...]` (200, with the other two edits left), so `dst` gets its own register;
- the index in a local of its own, so the table address loads after the shift;
- `dst[i] += v` in place of `*dst++ += v`: agbcc's strength-reduced pointer is a copy of `dst` (`adds r1, r5, #0`).

The decomp-repair rules `thumb_rom_word_table_literal_array`, `thumb_table_index_block_local` and
`thumb_counted_postinc_update_index` chain to 0 from the typed rewrite with `*dst++` (425 -> 450 -> 250 -> 0). The
first step scores worse, so a greedy chain that only accepts improvements stops there. The index rule matches an
assignment (`size = ...;`), not a declaration with an initializer.

Failed experiments: inline helpers for the loop or the table read (425, 530), `(x >> 14) * 4 + (u8 *)table` spellings
(210), `*(D + n)` (210), `s32 size` (200).

What is controlled evidence and what is one function: the scores are the app's judge on this one function.
