---
title: old_agbcc: a resolved handle and its object are one u32 local, with the dead bit16 test
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function looked like: a 109-instruction Thumb per-frame object callback that resolves a heap handle once
(`ldr r4, [r0]; ldr r1, [r1]; cmp r4, #0; beq; ldrh r4, [r4]; adds r4, r4, r1`), holds the result in `r4` across three
calls, and sets one-bit flags in the object. `old_agbcc -mthumb-interwork -O2`, the app's judge.

The source change, from a typed rewrite of the machine draft (bit-field flags, one `Obj *` variable):

- `Obj *o = curActorPtr; base = gRelocBase; if (o) o = (Obj *)(*(u16 *)o + base);` scored 35.
- Slot and base addresses in pointer locals first (`u16 **slot`, `s32 *bp`), then the two loads: 10. The one row left
  was `ldrh r0, [r4]; adds r4, r0, r1` for the target's `ldrh r4, [r4]; adds r4, r4, r1`.
- One `u32` local that is both the handle and the object (`((Obj *)e)->field` at every use), with
  `if (e) { e = *(u16 *)e; if (e & 0x10000) e = 0; e += base; }`: 0. `base = 0` in place of `e = 0` is also 0.
  The test is always false for a `u16` and leaves no instructions.

Failed experiments that would otherwise be repeated:

- The `u32` form ending in a separate `Obj *o = (Obj *)e;`: 535, with the dead test and without it.
- The `u32` casts form without the dead test: 10.
- A `static inline` resolver with the dead test, returning the pointer: 535.

What is controlled evidence and what is one function: one function. `agbcc-doubled-handle-test-dead-bit16` records the
dead test for another symptom; here it only settles which register the halfword load writes, and only together with
the single local.
