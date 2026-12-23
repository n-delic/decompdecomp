---
title: old_agbcc: one local for both branch temporaries, a dead bit test on a resolved pointer, and a fenced result flag
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

An 82-instruction fade step: a resolved 16-bit-offset pointer, an `if`/`else` on a signed step, a clamped `u16`
level, a hardware register write and an `s32` 0/-1 result, under `old_agbcc -mthumb-interwork -O2`.

The source changes, with the app judge's scores (machine draft 1065; first typed rewrite 1195):

- resolve the pointer in one variable and add `if ((u16)(u32)p & 0x10000) p = 0;` between the `ldrh` and the base
  add. It leaves no instruction, and makes `ldrh r5, [r5]` load in place where we had `ldrh r1, [r5]`;
- the step read by one arm and its negation in the other are one `u16` local declared outside the `if` (two
  arm-local temporaries: 50, shared: 10, register rows only);
- `do { done = -1; } while (0);` nested three deep (and `done = 0` once) so the result flag takes `r4` ahead of the
  resolved pointer. The wrappers are allocation weight only, not something a developer is likely to have written.

Exact (0) with all of them together.

Failed: `u32` or `int` for the shared local (290, 490); `u32`/`s16`/`int` for the separate arm locals, operand order
and `+=` forms (no change); the dead-test resolve as a `static inline` helper here (370, the slot load moves after
the base address).

One function's evidence: the shared temporary and the dead test have not been isolated on a second case.
