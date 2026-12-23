---
title: gba bucket insert postincrement and far member index
kind: function
compiler: agbcc (old_agbcc) -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA function of 44 instructions that takes a node off a free list and puts it at the head of a hash bucket, inside
one record with arrays at 0x40C and 0x50C and a byte counter at 0x60C. agbcc (old_agbcc) `-mthumb-interwork -O2`,
judged by the app.

The typed source was exact on its second compile: a record with the arrays and the counter as members,
`Obj *obj = &g->objs[id];`, `n = g->freeList[g->count++];`.

From the saved best (an m2c draft, 390) two edits were enough:

- `t = X; X = (u8) (t + 1);` as `t = X++;`: 390 -> 50. The old count then sits in the target's register.
- `u = 0x40C + t; v = *(u8 *) (p + u);` as a member array read, `((struct { u8 pad[0x40C]; u8 e[1]; } *) p)->e[t]`:
  alone 435, with the first edit 0. Both are the rule `thumb_place_postinc_member_index` (decomp-repair #4882).

Failed: `((u8 *) p + 0x40C)[t]`, the same indexing through a cast byte pointer, stays at 385 with the post-increment.
Pointer arithmetic and a member array are not the same to this compiler. `prove_chain.py --families all` on the best
had no child below 390 (1432 children), nor below 50 after the first edit (1268 children).

Controlled: the scores above, one edit at a time, on this one function.
