---
title: A hash-bucket fill loop needs an inline insert helper and the element array in a local (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA loop of 56 instructions that walks records of 0x18 bytes in an object and files each live one into a
256-bucket chain (`key = (u8)((x ^ y) >> 5)`; a free-list slot; `entry.next = head[key]; head[key] = slot`).
`old_agbcc -mthumb-interwork -O2`, judged with the app's judge (standalone worker, then the app).

A typed rewrite with the whole body in the loop scored 930 at best (the draft's saved best 885). Two changes matched:

- the insert written as `static inline void Add(Grid *g, u8 key, u8 i)`, called `Add(g, Key(o), i)`: alone 720. The
  target's `(g + 0x50C) + key` and `(g + 0x40C) + slot` sums, the key kept in a register to the second access, and the
  free-list counter's address in `ip` come from it;
- `Obj *objs = g->objs; Obj *o = &objs[i];` for `Obj *o = &g->objs[i];`: alone 870. loop.c then steps one element
  pointer (`adds r5, #0x18`) instead of a byte offset added to the object at each use. With both: 0.

decomp-repair rule `arm_member_array_base_local` writes the second step. The first is a repair request (moving a loop
body into an inline helper needs the block's live values).

Failed experiments that would otherwise be repeated: `o++` beside the counter (1460), an explicit `if`/`do` guard
(1115), `(Obj *)((u8 *) g + 0x618) + i` (no change), a sub-struct for the two tables (no change), and a
`prove_chain --families all --max-judged 0` from the best rewrite (905).

What is controlled evidence and what is one function: one function.
