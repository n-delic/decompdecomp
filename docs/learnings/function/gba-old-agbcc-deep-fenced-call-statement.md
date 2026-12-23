---
title: Old agbcc: a call statement six one-shot loops deep swaps two saved registers
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 170-instruction object state handler: an inline random-range helper twice, a chain of `callback` stores on a random
number, and a tail that calls an inline `set_anim` on the object and on a linked object. The target keeps a copy of the
parameter in `r4` (its only use is `adds r3, r4, #0; adds r3, #0x84`) and the resolved handle in `r5`; ours had the
two swapped (`ldr r5, [r0]` against `ldr r4, [r0]`), with every other instruction right.

The source changes, by the judge (the app's `fast_judge`, then its own verdict):

- A typed rewrite with the handle resolved through an inline helper: 700, then 235 with the table at `0x03005370`
  declared as an array symbol (`D_03005370[i & 0x7F]`) in place of a cast constant.
- The handle resolved in place in one variable, without `do { } while (0)` on the base read, and
  `if (h & 0x10000) h = 0;` on the handle: 35, register rows only.
- The call statement that reads the parameter copy (`set_anim(obj->anim, table[self->link != 0]);`) inside six nested
  `do { } while (0)`: 0. Four or five levels stay at 35; seven and eight are exact too.

Why, as far as measured: `.greg`/`.lreg` show the copy with 2 references over 48 instructions, allocated last of 16.
References inside a loop count more in flow.c (hypothesis: by loop depth), which raises the copy above the handle.

Failed experiments: resolving through an inline that returns the handle left an extra copy (555, 245 without the
bit-16 test); `self->slot` in place of `obj->slot` 40; the `self = obj` copy inside the loops 220; `prove_chain`
`--families all` from the 35 source found nothing. The rule `thumb_call_statement_fences` (decomp-repair #5231) now
offers the fenced statement as one child. One function, not a universal rule.
