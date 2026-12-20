---
title: IDO 5.3 -O1: frame scalars inside a matrix are its named members, and a one-line body
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-20
---

What the function (or case) looked like and the exact compiler and flags:

A 214-instruction display-list and matrix builder in an N64 puzzle game, IDO 5.3 `-O1 -mips1 -G 0 -non_shared
-Xcpluscomm -Wab,-r4300_mul` (the function's own profile, unchanged). It writes ten display-list commands through
block-local `Gfx *` temporaries, builds a matrix with one call, copies it, and in an 8-pass loop transforms a vector by
the first matrix, stores the result in the copy's translation row and converts the copy with `guMtxF2L`. The saved best
(119, from autopilot and five Haiku sessions) had every instruction right and a frame of 0xE8 where the target's is
0xE0: every stack row was 8 bytes off.

The source change, and the measured result before and after (scores, the judge used):

Edits from the saved best, scored with `fast_judge.py` (the app's own judge-worker) and confirmed with `setup.py try`
(the app recorded the match):

1. One statement per line. A search had left the whole body on one line; IDO's as1 orders statements on one line by
   its own priorities but keeps separate lines in source order (`same_line_run_offset_layout` has the evidence), so a
   `lui $at` came after an `andi` of the next statement: 119 -> 59. decomp-repair `packed_body_layout`.
2. m2c's `f32 sp90; f32 sp94; f32 sp98;` (the call's result copied out) lie inside `Mtx sp60` (64 bytes, 0x60..0x9F):
   they are its translation row, `m[3][0..2]`. Dropped as scalars and written as `sp60.m30 = sp48;` on a flat struct
   of named members over the same bytes (`typedef struct { f32 m00; ... f32 m33; } MtxFields;`, the copy
   `sp60 = *(MtxFields *)&spA0;`): frame 0xE8 -> 0xE0, 59 -> 53. decomp-repair `frame_scalar_aggregate_member`.
3. The block-local `void *sp40;` hoisted beside the other temporaries (`declaration_scope_hoist`, 53 -> 35) and every
   local declared in descending `spXX` order, since IDO -O1 gives each local a home in declaration order from the top
   (`ido_sp_declaration_order`, 35 -> 12).
4. The vector's stores in ascending offset order, `sp58 = 0.0f;` before `sp5C = -128.0f;` (`store_run_order`, 12 -> 0).

From the state after 1 and 2, `prove_chain.py --families all` reaches 0 by itself with the families of 3 and 4; from the
saved best it found nothing in 400 judged children, since no family offered either 1 or 2.

Failed experiments that would otherwise be repeated:

- The translation row as an array element: `sp60.m[3][0]`, `((f32 *)&sp60)[12]` and `M2C_FIELD(&sp60, f32 *, 0x30)`
  all scored 1350 with the frame right: IDO 5.3 at `-O1` addresses a constant array element of a frame struct through a
  register (`addiu $t4, $sp, 0x60; swc1 $f16, 0x30($t4)`), while a named member is stored off `$sp`
  (`swc1 $f16, 0x90($sp)`), as the target does. The same holds for the input and output vectors: `f32 v[3]` arrays
  scored 3225 (each element through a register); scalars or a `{ f32 x, y, z; }` struct give the target's stores.
- The earlier sessions' frame ideas: the nine block pointers as one `void *[9]` array, merging two of them, removing the
  -128.0f/0.0f stores (1009), dropping the sp90..sp98 copies without writing them into the matrix (771). None removed
  the 8 bytes; the scalars inside the matrix were the surplus (three homes, 12 bytes, rounded to the 8-byte frame).

What is controlled evidence and what is one function:

One function. The array-element versus named-member addressing is controlled on it (the same source with only the
spelling of the three stores changed: 1350 against 0). The new families were checked by running them on the states
before their edits: `packed_body_layout` on the saved best gives the 59 child, `frame_scalar_aggregate_member` on that
child gives the 53 child.
