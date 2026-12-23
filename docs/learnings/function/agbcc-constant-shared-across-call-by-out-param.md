---
title: old_agbcc: one pool constant used before and after a call came from an inline helper's out-parameter local
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function looked like (old_agbcc -mthumb-interwork -O2): two objects each yield a packed coordinate
(`(u16 high << 8) | u8 low`) plus -0x7800, before and after a call. The target loads 0xFFFF8800 once into a saved
register and reuses it after the call, and sets `add r3, sp, #4` just after the call.

The source change, and the measured result (the app's judge): the m2c draft was 490. A `static inline` helper
`get_pos(obj, &x, &y, &origin)` that reads both halves, stores `*origin = -0x7800;` and does `*x += *origin;
*y += *origin;`, called twice with the same caller local, was 20; a `do { base = *anchor; } while (0);` in the
handle-resolve helper then `nullable_offset_resolve` gave 0.

Failed experiments that would otherwise be repeated: a literal `+= -0x7800` in the helper (1085, the second use
reloads the constant), the constant as a by-value `s32` helper parameter (820), one local for it in the m2c draft
without a helper (840 and 1240).

Controlled or one function: one function. That the out-parameter keeps the constant in one pseudo is an
observation, not confirmed in the compiler source.
