---
title: A flag local and a resolved pointer swap saved registers until two of the flag's stores are fenced
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 174-instruction GBA actor state handler, written from its matched sibling: a resolved handle and a `stop` flag
(`stop = 0;` ... `stop = 1;` ... `stop |= 2;` ... `if (stop == 3)`). The target keeps the flag in r6 and the handle in r7;
ours had them exchanged (the 9 differing rows).

The `.lreg` dump gave the flag 5 references over 156 instructions and the handle 7 over 118, so the handle was allocated
first. GCC 2.x counts a reference inside a loop more.

Source change and result (the app's judge): from 45, `do { stop = 1; } while (0);` alone, `do { stop |= 2; } while (0);`
alone or `do { stop = 0; } while (0);` alone: 45. Any two of them that include the `|=` store: 0.

Also needed on the way (65 -> 45): the second open-coded animation set writes its zero local before the constant
(`u8 z = 0; a->id = 3; a->frame = z; a->timer = z;`).

Failed: reordering declarations, the flag's type (`u32`, `u8`), `stop |= 1` for `stop = 1` (265), resolving through a
`static inline` helper (535: registers right, one extra copy), `stop = 0` before the resolve (250).

One function; the rewrite is decomp-repair's `thumb_flag_local_store_fences` rule.
