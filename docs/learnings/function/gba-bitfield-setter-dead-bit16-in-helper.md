---
title: gba bitfield setter dead bit16 in helper
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 111-instruction movement setter: one heap handle resolved by a `static inline` helper
(`p = *slot; do { base = *anchor; } while (0); if (p) ...`), then a dozen one-bit sets and clears on two bytes of
the resolved object (`orrs` / `movs #N; negs; ands`), an animation reset (`&= 0xF7`, `movs r0,#0xF7`), and a few word
stores. old_agbcc `-mthumb-interwork -O2`, no calls.

Source change and result (app judge): written by hand with the object's flag bytes as 1-bit bit-fields and the reset
as a plain `u8` mask, the first compile scored 10. Both rows were the handle resolve: ours `ldrh r2,[r1]; adds r1,r2,r0`,
the target `ldrh r1,[r1]; adds r1,r1,r0`. In the helper, `p = (u16 *)((u32)*p + base);` became the split load, the dead
`if ((u32)p & 0x10000) p = 0;` and the add: 10 -> 0. The dead test compiles to nothing for a `u16` offset.

Failed, all still 10: swapping the add's operands, `u8 *` arithmetic, a `do { } while (0)` around the load or the add,
a named `u16 *` for the offset. Without the fenced base load the same function scored 385.

One function; the dead test itself is the known idiom. `thumb_handle_resolve_bit16_guard` now takes the helper form
with the cast offset read (decomp-repair #5109); `prove_chain --families all` did not reach it before.
