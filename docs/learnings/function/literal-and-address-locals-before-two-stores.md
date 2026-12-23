---
title: old_agbcc loads a number and a symbol address before the first of two stores (both in locals)
kind: function
compiler: old_agbcc
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a GBA screen setup function, `old_agbcc
-mthumb-interwork -O2`. After storing one callback to a global it stores a state number to a second global and a
callback to a member of the argument, and the target loads both values before the first store:
`movs r1, #2; ldr r2, =cb; ldr r0, =D_state; str r1, [r0]; str r2, [r6, #0x24]`.

The source change, and the measured result before and after (scores, the judge used): `D = 2; p->cb = &cb;` became
`{ s32 n = 2; void *f = &cb; D = n; p->cb = f; }` (a `static inline` setter taking both does the same): 415 -> 0 in the
app's judge. Rule `literal_and_address_locals_before_stores` (RetroReversing/decomp-repair #4890).

Failed experiments that would otherwise be repeated: only the address in a local, 355; the comma form
`p->cb = (D = 2, &cb);` and the two plain statements, 415. `prove_chain --families all` offered 314 children, none better.

What is controlled evidence and what is one function: the four spellings above were measured on one function.
