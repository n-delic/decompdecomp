---
title: A thunk-call near miss stays open while the app runs a library from before the family
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

A GBA game, a 32-instruction state change: if the object is already in the wanted state, store the callback argument
and return; otherwise set the state, reset a sub-record, keep the argument, store a second callback and call it. The
nearest claim handed it out at a saved score of 10 (two register rows: the callback's address in r1 in the target, r0
in the draft, which called libgcc's `_call_via_r1` thunk as a function). The running app's environment held
decomprepair 0.6.698, which has no `arm_call_veneer_indirect`, though main already pinned 0.6.704.

The source change, and the measured result before and after (scores, the judge used):

The call written through the pointer just stored (`((void (*)()) self->cb)(self);`). With decomprepair 0.6.704 from a
session's own environment, `prove_chain.py --families arm_call_veneer_indirect` took the saved best 10 -> 0 in one
step (4 children scored), and `compile_and_diff` recorded the match in the app.

Failed experiments that would otherwise be repeated:

None: no hand edit or other family was tried.

What is controlled evidence and what is one function:

One function. It is a second one of the shape in `call-via-thunk-after-store-app-confirmed`, here with an early return
before the stores. Before writing a family for a register-only near miss that ends in a call, run `prove_chain.py` from
a session on current main: the saved score may only be as new as the app's installed library.
