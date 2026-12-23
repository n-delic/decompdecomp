---
title: old agbcc two adjacent handle resolves split a low and a high register
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 284-instruction GBA object update (`old_agbcc -mthumb-interwork -O2`) resolves two heap handles one after the other,
with one base load, before a call. The target keeps the first resolved pointer in `r6`, the second in `r8` and a `-1`
flag in `r9`. Plain typed C kept the second pointer in `r6`, the first in `r7` and the flag in `r8` (score 2730).

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, then `compile_and_diff` for the 0).

- Second handle resolved through a `u32` local of its own, copied into the pointer at the end: 2730 -> 30.
- And the first resolved in place with a dead `& 0x10000` test (`p = (T *)(u32)*(u16 *)p; if ((u32)p & 0x10000) p = 0;
  p = (T *)((u32)p + base);`), the second with the same dead test on its word local: 10.
- And the member `p->x58` written at each of four flag tests instead of a local that cached it: 0. With the local, only
  the last test differed (`ands r1, r0` for `ands r0, r1`), because the value died there.

Both resolve steps are decomp-repair's `thumb_handle_resolve_through_word` rule; the last is on the repair list.

Failed experiments that would otherwise be repeated:

Resolve helpers as `static inline` functions returning the pointer (3575 to 4535), a ternary resolve (2370 at best),
the dead test on the first handle alone with no word local (no gain), swapping the two pointers' declarations,
`s32` or `u16` flag locals and `0x1010 & flags` (all 10).

What is controlled evidence and what is one function:

All of it is one function.
