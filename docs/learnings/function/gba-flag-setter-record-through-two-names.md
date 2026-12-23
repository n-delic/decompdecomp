---
title: gba flag setter record through two names
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 68-instruction GBA routine (old_agbcc -mthumb-interwork -O2): two `if (rand <= 0x7E)` arms set or clear flag bytes of
a record and store two words and a byte, then call a setter. The target keeps the parameter in one saved register and a
copy of it in another (`adds r4, r0, #0 ... adds r5, r4, #0`).

The match reaches the record through two names: the header fields (0x4, the pointer at 0x18) through the parameter and
the derived fields (the flags at 0x28, the words at 0x44/0x48) through `struct Obj *o = obj;`. Clean source with
one-bit fields for the 0x28 flags and a u8 `|= 1` / `&= 0xFE` behind 0x18 was exact at the first compile (0); the same
source with `o` defined as `obj` scored 1115, and with every second-block access through `o` 45.

From the app's saved best (m2c with the search's `__repair_hdr_arg0` alias and `opk0_` constant staging), judged by the
app's scorer: 115 -> 45 by undoing the staging in the stores (`*p = (opk0_ = 8, opk0_ |= x);` -> `*p = (x | 8);`), then
0 by writing the alias's accesses under offset 0x20 through the parameter. Either alone: 45 and 75. Undoing the staging
that feeds plain locals too: 425. Rules: decomp-repair `constant_operand_local_undo`,
`repair_hdr_alias_header_reads` (PR 4788). Before them, `prove_chain.py --families all` found no child under 115.

One function; no controlled test of the two-pointer shape beyond the variants above.
