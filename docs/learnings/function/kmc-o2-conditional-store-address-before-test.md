---
title: KMC 2.7.2 wheel-position rounding: a conditional-expression store computes its address before the test
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 149-instruction N64 racing-game routine (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own profile).
It copies a 12-byte zero record from rodata into a local (`Arg arg = D;`), rounds the x and z of four wheel positions
toward minus infinity into `s32 pos[4][2]` (`v < 0 ? (s32)(v - 0.99f) : (s32)v`), looks each up in a quadtree, keeps
the distinct (node, quadrant) pairs in two small arrays, calls a per-node collector on each, and calls an apply
function when the record was filled. The saved best was m2c's draft at 3580, with every local in one `s32 sp18[21]`.

The source change, and the measured result before and after (scores, the judge used):

All with `fast_judge` (the app's judge-worker), the app's `compile_and_diff` confirming the last:

- A typed rewrite from the target, with no tuning: separate locals in frame order (`s32 pos[4][2]`, `void *nodes[4]`,
  `s16 quads[4]`, `Vec3f *wheel[4]`, `Arg arg`, `s16 quad`), `arg = D_800D8CE8;` as a record assignment, a `u8` flag
  for the duplicate search (`andi 0xFF`), and each rounded value stored from inside its arm: 2455.
- The rounding into an `s32` temporary in both arms, then one store (`if (..) { t = ..; } else { t = ..; } pos[i][0] = t;`):
  315. The target's `mfc1` then `sw`, with the store copied into the `j`'s delay slot by reorg, says the value went
  through an integer register to one store after the join.
- Each element stored as one conditional expression, `pos[i][1] = (w->z < 0.0f) ? (s32) (w->z - 0.99f) : (s32) w->z;`: 0.
  The last row was the target's `move $a0, $a2` in the delay slot of the second `bc1f`: GCC evaluates the destination
  of a store of a conditional expression before the test (a copy of the row's induction variable), and stores after
  the join through it. Through the temporary the address is computed after the join, and the loop's induction
  variables come out in another order. Only the second element's store needs the form; the first changes nothing.
  `X = t = c ? a : b;` and `X = c ? a : b;` (no casts) also give 0; `t = c ? a : b; X = t;` stays 315.
  decomp-repair rule `branch_temp_store_fold` (#4434).
- From the saved best, m2c's three word copies of the record (`sp18[18] = *(s32 *)((char *)&D + 0); ..`) as one record
  copy (`*(W3 *) &sp18[18] = *(W3 *) D;`) alone: 3580 -> 1495. No rule can check that the subscripts are consecutive
  yet (repair request 1797954749-ce77).

Failed experiments that would otherwise be repeated:

- With the temporary, the `pos` row spelled other ways (`s32 pos[8]` with `[i * 2]`, a `{ s32 x, z; }` record,
  `*(pos[i] + 1)`, a row pointer set at the top of the loop): 315 each, identical code. A row pointer stepped in the
  `for` header: 505. A row pointer assigned between the two halves (`p = pos[i];` then `p[1] = t` after the `if`) is
  exact only when it is assigned before the second `if`; the conditional expression is the plain form.

What is controlled evidence and what is one function:

One function. The address-before-test reading comes from the target's code and the measured spellings, not from
reading `expr.c`; treat it as a hypothesis until the next case.
