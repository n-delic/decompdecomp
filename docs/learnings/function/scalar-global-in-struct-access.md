---
title: a scalar global read as g[0] keeps its load in a loop that stores into an array
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 338-instruction N64 menu handler (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): a per-player input loop, a
"all players locked" byte loop, a no-repeat random draw, then a reset of a `s16 [4][4]` table over the player count
and some global stores. Two symptoms once the rest was right:
- the player-count loop around the table reset re-reads the count each pass (`lui $v1; addiu $v1,%lo(count)` then
  `lbu $v0,($a2)` at the loop's end); written `j < gNumPlayers` the load is hoisted out of the loop;
- a `lhu` from a halfword table sits after a scalar global's `sh $zero`; written as a plain scalar the scheduler moves
  the load above the store.

The source change, and the measured result before and after (scores, the judge used):

Declare the "scalar" as an array and read it as element 0: `extern u8 gNumPlayers[];` with `gNumPlayers[0]` (715 ->
355; the same with a struct-member read `((struct { u8 n; } *)&gNumPlayers)->n` in that one loop), then
`extern s16 gMenuChoice[];` with `gMenuChoice[0] = 0;` (300 -> 0). Judge: `fast_judge.py` (the app's judge-worker),
confirmed by the app's `compile_and_diff` (recorded 0).

Hypothesis (read from GCC 2.7.2's alias rules, not traced): `true_dependence` lets a `MEM_IN_STRUCT_P` access through a
varying address (the table store `a[i][j]`, the table load `t[k]`) not alias a fixed-address scalar, so loop.c hoists
the scalar's load and sched moves the table load above the scalar store. An array element is in-struct too, so the
two may alias and both stay put. In the game the count is probably a member of a record (the bytes before and after it
are other tables).

decomp-repair family `scalar_global_array_view` offers one child per scalar global the function reads; from the
300 source its `gMenuChoice` child judges 0.

Other edits that mattered on the way (hand rewrite of m2c's draft, 6479 -> 745): read the pad word afresh in each
`&&` test (a local `b` let fold-const merge `(b & 0x10) && (b & 0x40)` into one mask compare); the call before the
sfx id (`cur = f(i, 4); sfx = 0x1A;`, the id lands in the `jal` delay slot); `all &= lock[i] != 0 ? 0xFF : 0` on a `u8`
for `sltu; negu; and` (`-(x != 0)` gave `beql`); `randomIndex` returning `s32` (an `s16` adds a sign extension); one
`u32` local reused for the random value and the table's outer counter (register choice, 355 -> 300).

Failed experiments that would otherwise be repeated:

`volatile` read of the count (1052), `*(gMenuChoices[i] + j)` (855), `s32` or `u8` outer counters (750, 1467),
a pointer walk in the duplicate check (760), swapping the two tail statements (no change), the third global
`D_8011F7E0[0]` instead of `gMenuChoice[0]` (180).

What is controlled evidence and what is one function:

One function; the two array-view steps are each measured alone from the source before them.
