---
title: old_agbcc keeps a two-armed minimum or maximum when the first arm is cast
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 151-instruction tile-strip redraw (two loops over a scrolled map layer, each calling a tile writer) has a maximum and
a minimum that keep both arms: `cmp r0, #0; ble; adds r4, r0, #0; b; movs r4, #0` and
`adds r5, r3, #0; b; adds r5, r0, #0; b`. A plain `x > 0 ? x : 0` or an `if`/`else` comes out as
`movs r4, #0; cmp; ble; adds r4, r0, #0`, because `jump.c` turns a two-armed assignment into `v = b; if (c) v = a;`
when each arm is one instruction.

The source that matched (verified, the app's judge, score 0):

```c
u32 end; s32 t;
t = layer->y >> 5; t--; i = t > 0 ? (s16)t : 0;
t = layer->y + 0xF0; end = (t >> 5) + 1 < layer->width ? (s16)((t >> 5) + 1) : layer->width;
for (; i <= end; i++) { ... }
```

Controlled, from that matched source with the app's judge:

- dropping `(s16)` from the maximum's arm: 1785; from the minimum's arm: 860. The cast is two shifts when the
  two-arm conversion runs and is deleted later by combine (the mechanism is a hypothesis; the scores are measured);
- giving the minimum's temporary its own variable instead of sharing `t` with the maximum: 110, only registers (the
  shift of the maximum then lands in the loaded value's register);
- `if (t > 0) i = (s16)t; else i = 0;` instead of the ternary: also 0.

The same function also needed: `u32 a : 1` bit-fields for the flag tests (`lsls #30; cmp; bge`; `u8 a : 1` gives
`movs`/`ands`), a `u16` column variable read through `(s16)`, and one `s32 i` holding first the column and then the
loop counter.

The decomp-repair rule `ternary_min_max_arm_narrow_cast` writes the casts. The shared temporary has no repair.
