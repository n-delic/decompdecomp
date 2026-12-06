---
title: arm_call_veneer_indirect alone takes a stored-callback call from its first draft to a match
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

A GBA game, a 32-instruction state change: clear three words, reset a sub-record unless it is already in the wanted
state, store two callbacks into the object, then call the second one. Saved at 10 with two register rows: the target
loads the last callback's address into r1 (`ldr r1, =f; str r1, [r2, #0x20]; adds r0, r2, #0; bl sub_X`), the draft
into r0. `sub_X` is libgcc's `_call_via_r1`, so the source called a function named after the thunk's address.

The source change, and the measured result before and after (scores, the judge used):

`self->cb = f; sub_X(self);` written as a call through the pointer just stored,
`((void (*)(void *)) self->cb)(self);`. 10 -> 0 in the app's judge. With decomprepair 0.6.704, `prove_chain.py
--families arm_call_veneer_indirect` takes the saved best (10) to 0 in one step (isolated judge), and with
`--families all` the two earliest compiling drafts of the same function (75, one with `M2C_FIELD` spellings and one
with record typedefs) also go to 0 with that family alone. No new family was needed.

Failed experiments that would otherwise be repeated:

None. The `do { } while (0)` the saved best had around the sub-record stores (left by `guarded_body_scope`) makes no
difference once the call is indirect.

What is controlled evidence and what is one function:

One function. It confirms in the app what `call-via-thunk-drafted-as-a-direct-call` measured in isolation for a call
after a store. The saved best had stayed at 10 because its attempts predate the library release with the family.
