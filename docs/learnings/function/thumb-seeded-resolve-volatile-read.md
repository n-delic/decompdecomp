---
title: A rebased pointer read once needs a seeded result and a volatile read for its copy to survive (GBA, old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 32-instruction GBA caller rebases a pointer from work RAM when it is not null (the shape of
[thumb-nullable-offset-helper](thumb-nullable-offset-helper.md)), compares one of its words with the same word of its
argument and tail-calls one of two functions, returning the result. The target keeps four registers (`push {lr}`):
`ldrh r1, [r1]; adds r1, r1, r0; adds r0, r1, #0; ldr r1, [r2, #0x5c]; ldr r0, [r0, #0x5c]`. The m2c draft (which left
the pointer unset on one path) scored 1120; the address helper with its offset fence, result read once, 895 with the
helper's pseudo used directly and a saved `r4`.

The source change, and the measured result before and after (scores, the judge used):

- `Obj *o = 0; o = resolve_entry(&table, &base);` and the single read through a volatile
  (`((volatile __typeof__(*o) *) o)->m5C`, or a `volatile u32 m5C;` member): 895 -> 0, with the helper's
  `if ((u32)entry & 0x10000) entry = 0;` fence (without the fence 125: `ldrh r4, [r1]; adds r1, r4, r0`).
- The seed alone: 895. cse keeps the copy (the destination is referenced before), but combine folds it into the load.
- The volatile read alone: 895. cse substitutes the helper's own pseudo before combine runs.
- Without the `do { base = *anchor; } while (0);` in the helper: 745.

Failed experiments that would otherwise be repeated:

Inline getters and comparison helpers, `s32` results, ternaries, early returns, `goto`, declaring the parameter or
member types otherwise: 735 to 1510. `agbcc` and `-O1` give nothing that `old_agbcc -O2` does not.

What is controlled evidence and what is one function:

One function; the mechanism is read from the `-dj -ds -dc` dumps. The seed and the volatile are scaffolding (a dead
store and a qualifier that change nothing the program does), as is the fence. decomp-repair rule
`arm_seeded_resolve_volatile_read` (RetroReversing/decomp-repair#4943) offers the seed and the volatile read together.
