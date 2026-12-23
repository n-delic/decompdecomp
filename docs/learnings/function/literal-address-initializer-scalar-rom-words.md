---
title: literal address initializer and scalar ROM words as symbols (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A GBA object setup of 32 instructions (`push {r4, r5, lr}`; a RAM base held in `r5` from the first
instructions, two member stores of 0, a call taking two halfwords read from ROM, a byte copied from the base,
a second call). The m2c draft, with a fixed address set just before its use, judged 460, and no child of 210
from `prove_chain.py --families all` improved on it.

The source change, all three edits needed (app judge):

- the address local set by its declaration, `char *p = (char *)((void *)0x03005030);`, not by a later
  statement: 460 -> 245 alone;
- the scalar ROM reads named, `D_08022648[0]` and not `*(s16 *)0x08022648`: 720 alone, 245 -> 225 after the first;
- the single-use `arg_load = ...;` inlined into the call: 755 alone, 225 -> 0 after the other two.

A plain typed rewrite (a record with members at their offsets, `u8 *p = D_03005030;`, `extern s16` tables) was
exact at the first compile. Naming the RAM address was not needed: the other three edits reach 0 with the cast
literal left in place.

The rules are decomp-repair #4899 (`literal_address_local_initializer`, a second site in
`thumb_rom_word_table_literal_array`); `assignment_at_use` does the third edit. Controlled for the edit table;
one function for the claim that agbcc orders argument loads by the pool word's kind.
