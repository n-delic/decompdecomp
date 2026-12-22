---
title: A for loop's copied entry test sets the spill-slot order; a guarded do-while puts it first (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's track-link builder (143 instructions, KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`).
It is a loop over `i < G`, where `G` is an s16 global whose address is also the base of a row table
(`s16 (*links)[40] = (s16 (*)[40])(&G + 0x13)`). There are three float reads per record from a separate
record array, and an inner `j` loop with calls in three arms. Many values live across the calls, so the
frame has spill slots.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. Haiku's draft was 3691; a typed clean rewrite 5555; the floats read through their own record
array `D[i].x` (keeps the `i*0x50` offset giv and `sym+off($reg)` loads) 1905; the links table through a
`s16 (*)[40]` pointer off `&G` 1050; an explicit guard `i = 0; if (i < *tbl) do {..} while (i < G)`
441; the inner bound read as `u8 T[]` element `T[0]` 6 (the library's `loop_bound_record_read` makes that step).

The last 6 was only spill-slot order. With the guarded do-while, the dead compare pseudo of the guard
got an early slot. In the target the dead slot is last: it is the entry test that jump1's
`duplicate_loop_exit_test` copies for a `for` loop, and the copy gets a late pseudo number (pseudo 202 in the dumps).
Slots are handed out in regno order, so the loop has to be a `for`. On its own the `for` gave 705
(the prologue shares a register differently when `links` is set before the loop). What gave 0 was both of:
- the bound read through a one-member record view of the addressed global:
  `i < ((struct { __typeof__(G) n; } *) &G)->n` (a named one-member struct, `G[0]` on an array
  declaration and a redeclared record all work too);
- `links = (s16 (*)[40])(&G + 0x13);` assigned at the top of the loop body, not before the loop.

Each alone stays at 705. Together they reach 0. decomp-repair's rule `addressed_loop_bound_record_view` (#4442) makes
both edits from the plain `for` form. The guarded do-while to `for` step is on the repair list.

Failed experiments that would otherwise be repeated:

- A `for` with the plain `G` bound and `links` before the loop: 705.
- A row pointer `s16 *row = links[i]` for the stores: 2652.
- A macro for the links table named like a struct member: the preprocessor rewrote the member (no score).

What is controlled evidence and what is one function:

One function. The spill-slot reasoning (slots in regno order, the copied entry test's late pseudo) comes from
its RTL dumps, not a controlled test.
