---
title: a two-arm state handler needs its resolve helper's base load fenced and the dead bit 16 test
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 70-instruction GBA enemy state handler: a handle resolved against the heap base, then a two-case `switch`
(both arms end in "timer is zero: set it, return -1", otherwise a shared countdown).

- Saved permuter best (m2c with an unused `long long` and a goto into a block): 935.
- Typed record, a plain `switch`, `if (self->timer != 0) self->timer--;` after it, `self->step++;` as its own
  statement before the modulo call: 55 with a `static inline` resolve taking `(u16 **slot, u32 *bank)`.
  Only registers differ. Passing the slot and base values instead of their addresses scored 315 to 675.
- `do { base = *bank; } while (0);` in the helper: 10 (`ldrh r2` where the target has `ldrh r1`).
- The dead test `if ((u32)h & 0x10000) h = 0;` alone: 55. Together with the fence: 0.

Repair: decomp-repair `thumb_handle_resolve_bit16_guard` does both in one child (decomp-repair PR 4985).
`prove_chain.py --families all` from the 55 and 10 forms found nothing before it.

One function; which of the two the original source had in its place is not known (scaffolding).
