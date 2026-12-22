---
title: kmc272 cross product stored field read back
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's camera-matrix builder of 110 instructions (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): a
stack vector set to a cross product plus a position, row 1 of a 3x3 float matrix rotated by `mulMat3Vec3`, row 0 set to
`(cosineF(a), 0.0f, -sinf(a))`, then row 2 = row 0 x row 1 and row 0 = row 1 x row 2, all through one pointer, and a final
`mulMat3Vec3`. The target reloads most fields after each store but keeps the last stored value (row 2's z, and row 0's
z after `-sinf`) in its register for the next statement: cse keeps a store's value for the following read, and any
other store in between makes it a load.

The source change, and the measured result before and after (scores, the judge used):

The saved m2c draft (1305, the app's judge-worker through `fast_judge.py`) wrote row 0's x with row 2's z expression
recomputed inline, `r1y * (r0x * r1y - r0y * r1x) - r1z * r2y`: two `mul.s` and a `sub.s` the target never has.
1. Read the just-stored field back instead (`r1y * r2z - r1z * r2y`): 1305 -> 70 (alone).
2. Row 0's y written `r1z * r2x`, not m2c's `r2x * r1z`: alone 1310, after 1: 70 -> 0.
Writing the whole function naturally (a `{ f32 x, y, z; }` struct, cross products in x, y, z order) was exact at the
first compile; the m2c temporaries for the stack vector and `-sinf`'s local are neutral (both 0 when put back).

decomp-repair rule `stored_expression_field_reread` (RetroReversing/decomp-repair#4256) makes edit 1 from the draft;
`commute_factor` then reaches 0 by itself (`prove_chain --families all`: 30, 20, 0).

Failed experiments that would otherwise be repeated:

`prove_chain --families all --max-judged 2000` on the draft with library v0.6.716: none of 834 children improve. An
earlier agent replaced the `temp_fv0` local with the field read in row 2's x: no change (1305 alone, 70 after 1).
Rewriting without the stack vector's first stores scored 3331: the target stores the cross product and then the sum.

What is controlled evidence and what is one function:

Each score is the app's judge on this one function; the edits were measured alone and together from the saved draft.
The cse reading is a hypothesis drawn from the target's loads, not checked in cse.c.
