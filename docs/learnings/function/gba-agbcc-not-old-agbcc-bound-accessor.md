---
title: GBA functions that only match with agbcc, not old_agbcc, in an old_agbcc project
kind: function
compiler: agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

Three neighbouring ARM/Thumb functions (135 to 144 instructions) of a GBA game whose project compiler is `old_agbcc
-mthumb-interwork -O2`, sharing one global state record: a list of pointers indexed by a current-buffer number, read
through `static inline` accessors (`CurList()[0]` the bank, `CurList()[1]` the actor).

Measured with the judge, identical C, flags unchanged:

- function A: 110 under `old_agbcc`, 0 under `agbcc`.
- function B: 70 under `old_agbcc`, 0 under `agbcc`. The rows were a `ldrh` of a `u16` field loaded after, not before,
  the other operand of a `muls`: old_agbcc's combine folds the load into the multiply.
- function C: 0 under both.

So on a GBA near miss under one of the two agbcc builds, try the other before more spellings. A `lsls #16; lsrs #16`
pair around a flag that is then stored as a word was `s32 flag = (u16)(x & mask);` (function A: a `u16` local
kept a second copy in a high register).

Source changes that closed the last rows:

- `{ Bank *b = CurBank(); b->objs[b->hdr->base + i] = ...; }` instead of
  `CurBank()->objs[CurBank()->hdr->base + i] = ...;` (40 -> 0; `prove_chain.py --families all` found no child).
- An indexed store through the pointer list written directly,
  `((Obj *)((void **)G->banks[G->cur])[k])->m8[0] = ((void **)G->banks[G->cur])[1];`: through the accessor it was 350.

Failed on the way (old_agbcc, the `muls` load order): a named local, `u16`/`u32`/bitfield field types, casts and masks
on the load, inline helpers for the multiply. `do { w = x; } while (0)` and a `volatile` field only move the rows and
are not needed under agbcc.

One controlled comparison per function; not a rule about which build a whole file used.
