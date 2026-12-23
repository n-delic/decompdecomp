---
title: old agbcc resolve dead test with the cleared global behind a pointer local
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 28-instruction GBA flush callback: read a byte count global, resolve a 16-bit heap handle with a `static inline
resolve_entry(u16 **slot, u32 *anchor)` helper, copy with the resolved pointer and the count, then clear the count.
The target keeps the count's address in `$r4` across the call and loads the handle's offset into the handle's own
register (`ldrh r1, [r1]; adds r1, r1, r0`).

From the typed rewrite (10, `ldrh r3`), judged by the app's judge-worker:

- the dead test in the helper (`p = (u16 *)(u32)*p; if ((u32)p & 0x10000) p = 0; p = (u16 *)((u32)p + base);`) alone:
  235 (the test splits the block and the count's address is loaded again for the clear);
- `u32 *n = &D_count; u32 v = *n; ... *n = 0;` alone: 10;
- both: 0 (decomp-repair `thumb_resolve_dead_test_global_pointer_local`, #4924).

`-fno-expensive-optimizations` also reached 0 without either change; the default profile was kept. From the second
state the library's `nullable_offset_resolve` also reaches 0; from the first it does not.

One function; not a controlled test.
