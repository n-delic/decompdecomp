---
title: agbcc call term built in the result local, and a handle resolve's dead test with a one-shot loop
kind: finding
compiler: old_agbcc
evidence: observation
date: 2026-12-23
---

A GBA function picking a random target position (83 instructions, `old_agbcc -mthumb-interwork -O2`), app judge.
A saved m2c best at 1205 was exact after a typed rewrite and these edits:

- Records for the object, its animation and the level's `info[]` array member, and both handle addresses as extern
  symbols (a literal `0x03000000` builds the address with `movs`/`lsls`): 1075 -> 80.
- The handle resolved by a `static inline` helper, and the second pick kept in its own local rather than `y -=`: 80 -> 30.
- In the helper, the base read in `do { base = *anchor; } while (0);` and `h = (u16 *)(u32)*h;
  if ((u32)h & 0x10000) h = 0; h = (u16 *)((u32)h + base);` (the dead test compiles to nothing): 30 -> 15.
- `ry = y - ((f(..) + K) << 8);` written as `ry = f(..) + K; ry = y - (ry << 8);` in both arms: 15 -> 0. The term and
  the result then share a register. decomp-repair rule `shifted_call_term_in_result` (#4959).

`ry = (f(..) + K) << 8; ry = y - ry;` scored 5, so the shift belongs in the final statement.
