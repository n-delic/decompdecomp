---
title: A resolved handle's local reused for the member compared against it keeps the pointer copy (GBA, old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 64-instruction GBA object state, `old_agbcc -mthumb-interwork -O2`. It resolves a heap handle
(`ldr r1, =slot; ldr r0, =base; ldr r1, [r1]; ldr r0, [r0]; cmp r1, #0; beq; ldrh r1, [r1]; adds r1, r1, r0`), then
copies it (`adds r0, r1, #0`) and reads the caller's member into the handle's own register
(`ldr r1, [r3, #0x5c]; ldr r0, [r0, #0x5c]; cmp r1, r0`). Inline resolve helpers coalesce the copy away.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. `other = (Obj *)h; h = self->m5C; if (h < other->m5C)` with one `u32 h` for the handle: writing `h`
again while `other` lives keeps the copy. From a saved best of 215 the exact source also has the slot's address put in
`h` first (`h = (u32)s; ...; h = *(u32 *)h;`), that line before the base address's, and a dead
`if (h & 0x10000) h = 0;` between the halfword load and the add. Score when one is taken out of the exact source:
the reuse 230, the address in `h` 50, the order 20, the dead test 10.

Failed experiments that would otherwise be repeated:

Returning the pointer from a `static inline` resolve, in many forms, never gives the copy (an earlier worker's note).

What is controlled evidence and what is one function:

One function for the whole match. decomp-repair rule `thumb_handle_reused_for_compare`
(RetroReversing/decomp-repair#5091) does the reuse step: on the exact source with that step undone its one child is
exact. The address and order steps have no rule. The dead test and the reused local are scaffolding: they change
nothing the program does.
