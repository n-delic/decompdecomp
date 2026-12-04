---
title: agbcc loop bound conditional folded per arm
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

A 35-instruction loop of a GBA game (`old_agbcc -mthumb-interwork -O2`) calling a helper for each list entry while
`i < (g->mode == 0 ? a->p->n + a->extra : a->p->n)`. The saved best (m2c's `for (;;) { if (c) { v = ..; } else { v = ..; }
if (i >= v) break; ...; i += 1; }`, block order already fixed by the permuter) had only register rows: the bound in r1
(`ldr r1, [r0, #0xc]; ldr r0, [r4, #0x14]; adds r1, r1, r0`) where the target has r0 (`ldr r0, ..; ldr r1, ..;
adds r0, r0, r1`).

The rule (read in agbcc's `gcc/fold-const.c`, the binary-operator-over-COND_EXPR case): `i < (c ? x : y)` with `i` a plain
variable folds to `c ? i < x : i < y`. Each arm computes and compares its own bound, so the bound is a block-local pseudo
(local-alloc gives it r0), and the two compare-and-branch tails are cross-jumped into one afterwards. A local set in
both arms and read after the join is a pseudo live across blocks (global.c, `-dg`: three globals, the bound among them),
and lands in r1.

The source change, and the measured result before and after (scores, the judge used):

`while (i < (c ? .. : ..)) { ...; i += 1; }` (or `for (i = 0; i < (..); i++)`): 25 -> 0 (standalone judge, then the app's
compile_and_diff); `old_agbcc -dl -dg` by hand on both shows the bound's pseudo leaving the global list. Typed structs and
a symbol for the global pointer are optional: the M2C_FIELD spelling with the `while` test is exact too. decomp-repair
`branch_value_loop_test` offers the conditional in place and, for an endless loop the two statements open, the `while`.

Failed experiments that would otherwise be repeated:

The conditional written into the `for (;;)` loop's break test in place: 360 (the loop's block order changes). The
conditional assigned to the local (`v = c ? x : y;` then the break test): 1360. `base_offset_member_index` (from an
earlier run): 35.

What is controlled evidence and what is one function:

The fold rule is read in the compiler source and the allocation in its dumps; the scores are one function.
