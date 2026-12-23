---
title: old agbcc repeated random range diamond is a static inline value helper
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 154-instruction Thumb function, compiler `old_agbcc -mthumb-interwork -O2`, picks four random values between two
`u16` bounds each, with `ldrh` of both bounds, `cmp`, `bhs`, and two `bl` pairs per value. m2c's draft wrote every
site out as `if`/`else if`/`else` with temporaries (score 4830).

Source change: typed records, an inline `set_anim` with its own `if (s->m8 != v)` test, and two helpers,
`static inline u32 RandN(u32 n) { return F(G(), n); }` and `static inline u32 RandRange(u32 a, u32 b)` that returns
`RandN(b - a) + a`, `RandN(a - b) + b` or `a` from its three arms. Measured on the app's judge: 230, then 0 once the
second arm's two results had block locals of their own (`walk_shape_chain` finds that last step from the 230 source).

Failed: the same source with `RandRange` written out by hand at each of the four sites (`u32` copies of the bounds)
scored 7175, so the helper is needed here, not only readability.

One function; the helper shape also appears in matched neighbours of the same game.
