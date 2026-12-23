---
title: Thumb, a byte literal stored through a block local loads the constant before the address
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 40-instruction GBA object shutdown (two calls on a
saved word, a flag bit set through a resolved handle, then a byte global set to 0xFF), `old_agbcc -mthumb-interwork -O2`.
The target ends `movs r1, #0xFF; ldr r0, =D; strb r1, [r0]`; `D = 0xFF;` gives `ldr r1, =D; movs r0, #0xFF`.

The source change, and the measured result before and after (scores, the judge used): `{ u8 v = 0xFF; D = v; }` with `D`
declared `u8`: 270 -> 60 on a first hand rewrite, 255 -> 45 on the handle-resolve version; then `run_weight_scope` (library)
took 45 -> 0. The handle is the inline `resolve_entry` helper a matched neighbour uses (load slot, `do { base = *anchor; }
while (0)`, halfword offset, dead `& 0x10000` test, add). The m2c draft had also lost both calls' argument. App judge.

Failed experiments that would otherwise be repeated: a pointer local for the word global (400), `obj = 0` as a last
statement, a sub-object local, `register` (all 45, the r4/r5 swap is `run_weight_scope`'s).

What is controlled evidence and what is one function: one function. decomp-repair rule `arm_global_literal_through_local`
(#4933) writes the store, gated on the target loading the constant first.
