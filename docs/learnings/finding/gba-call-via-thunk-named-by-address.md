---
title: Naming the call-through-register thunks in draft assembly makes m2c write the indirect call
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

agbcc calls through a function pointer with `bl _call_via_rN`. The GBA split names the thunk's own row
`_call_via_rN`, but luvdis writes every call site as `bl sub_ADDRESS`, so m2c drafted a plain call to a function of
that name (see "a call through _call_via_rN drafted as a direct call"; `arm_call_veneer_indirect` repairs saved
drafts). m2c reads `bl _call_via_rN` as a call through rN, so the app now writes the thunk's name into the assembly
drafts and briefs read (`consoles/gba/split.py`, `thunk_calls`).

The source change, and the measured result before and after (scores, the judge used):

Isolated judge, fresh m2c drafts of one GBA game. A guarded call: the draft becomes
`temp = self->update; if (temp != NULL) { temp(); }` (20) and `indirect_call_passthrough` alone takes it to 0. An
18-instruction function whose parameter is kept across two calls: the new draft (160) goes to 0 with
`entry_parameter_copy` alone.

Where the pointer was just loaded from a literal pool and stored (`self->update = f; self->update(self);`), m2c
resolves it and would write `f();`, which links to `f` and not the thunk, so the old spelling stays there.

Failed experiments that would otherwise be repeated:

A second library family for the saved drafts duplicated `arm_call_veneer_indirect`, merged while it was in checks,
and was closed.

What is controlled evidence and what is one function:

Isolated runs on a few functions of one GBA game; no draft made with this change was submitted to the app.
