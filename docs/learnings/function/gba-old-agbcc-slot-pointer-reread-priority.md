---
title: GBA two-sprite animation setter: a member address reread inside four one-shot loops takes the lower register
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 72-instruction object update: resolve a nullable handle from `obj->child`, set an animation on the object's own
sprite from a table byte plus a constant, set a second one on the resolved object if `obj->child`, count down a byte.

Source changes, app judge: m2c draft saved best 600; typed rewrite with an inline setter over the object (it loads the
sprite itself, after the table value) 475; a copy `self = obj` used only for the flag clear 70; then, only together, 0:

- `u16 **slot = &obj->child;` passed to the resolve helper and reread as `c = *slot;` inside four nested
  `do {} while (0)`: the loop depth weights the address above the resolved handle, which then takes r5 and leaves r4 to
  the address. Three nested loops score the same as none (40); four give 0.
- the helper's dead bit 16 test zeroing the base, `if (p & 0x10000) base = 0;`, so the offset loads into the handle's
  own register (`ldrh r5, [r5]`);
- `s32 n = table[i][0]; n += 9; do { set(obj, n); } while (0);`, which puts the table address in r1 and the index in r0.

Failed: swapping the resolve helper's spelling, local variants of the table index, and fencing the reread as
`c = obj->child` (1220) instead of `*slot`. The rule `thumb_resolve_guard_slot_reread_fenced` (decomp-repair #4934)
makes all of it from the typed rewrite (70 -> 0). One function; the four-loop threshold is from that function only.
