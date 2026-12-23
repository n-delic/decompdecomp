---
title: A guarded handle resolve that tests the handle twice (unsolved)
kind: experiment
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

Target shape, seen in about 30 open functions of one GBA game and in none of its matched ones: an outer
`if (self->handle)` around a resolve that tests the handle again, `ldr r3, [r0]; cmp r3, #0; beq; ldr r0, =BASE;
adds r4, r3, #0; ldr r0, [r0]; cmp r4, #0; beq; ldrh r4, [r4]; adds r4, r4, r0; b`, else `movs r4, #0`. The inner
`beq` lands on the then-arm's own `b` over the else arm.

On one 60-instruction case, `old_agbcc -mthumb-interwork -O2`:

- Under the default flags every spelling tried folds the inner test away (inline helpers, `do {} while (0)` at each
  place, `goto`, `u32` or pointer handle), score 770. `-fno-cse-follow-jumps`, `-fno-cse-skip-blocks`,
  `-fno-thread-jumps` and `-O1` don't keep it.
- With `-fno-rerun-cse-after-loop` added, `anchor = &base_word; o = (Obj *) self->handle; do { base = *anchor; }
  while (0); if (o != NULL) o = (Obj *) (base + *(u16 *) o);` reaches 20. Left: `ldrh` into another register, and the
  inner `beq` goes past the `b` instead of to it.
- `agbcc` instead of `old_agbcc` is far worse (over 1000).

Not solved; the flag is not established for this game.
