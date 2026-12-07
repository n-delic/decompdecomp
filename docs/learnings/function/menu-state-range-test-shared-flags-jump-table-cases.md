---
title: menu state range test shared flags jump table cases
kind: function
compiler: SN64 GCC 2.7.2 (0001 + 0004 assembler) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A ~770-instruction menu draw function in an N64 racing game: two switches on a menu state (both linked as jump tables), two pulse-flag loops, and an equality pair on a menu byte. SN64 GCC 2.7.2 with the 0001 cc1 and the 0004 assembler, `-G0 -mips3 -O1 -mgas -meb -mhard-float`. The project default (0001 assembler) split the f20 save into swc1 pairs, so the function needs the as0004 profile per function.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge. 770 (saved) -> 170 with the as0004 profile. `(u32)(x - 3) < 2U` with x cached in a local -> `G == 3 || G == 4` reading the global twice: GCC 2.7.2 itself folds this into the range test but reloads G, giving 65 (new decomp-repair family `range_test_equality_pair`). One s8 counter for both loops and one u8 local for both pulse flags: 65 with only s1/s2 swapped. In the else branch the string pointer staged through the reused var_s1 (`var_s1 = (s32)(base - 0xDC6); f(..., (u8 *)var_s1, ...)`) made the code identical, leaving only jump-table differences. Fixing the case-label sets of both switches against the ROM tables (read_data) gave 0.

On a sibling function, `T v = e; if (v) {` -> `if (e) { T v = e;` (a guard that tests e again) produced the temp and the delay-slot copy the original has: 805 -> 675 (new family `guard_initializer_retest`).

Failed experiments that would otherwise be repeated:

Keeping the range test in the C and only changing variable types stayed at 170. No existing family's children of the saved source reached the equality-pair shape. `dead_local_stage` covers part of the var_s1 staging step (65 -> 25), not all of it.

What is controlled evidence and what is one function:

The range-test fold is a GCC 2.7.2 behaviour seen in this function only, and the family's unit tests are controlled. The guard re-test was seen on one sibling function. The jump-table steps apply to any function with a linked jump table.
