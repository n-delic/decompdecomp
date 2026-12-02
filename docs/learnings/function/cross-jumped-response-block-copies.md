---
title: A goto into an else head was two cross-jumped copies of the block
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: verified
date: 2026-12-02
families: else_head_goto_copy, or_not_arm_swap, shared_index_row_split, loop_float_literal_inline
---

What the function (or case) looked like and the exact compiler and flags:

A 537-instruction collision response in an N64 game (SN64 GCC 2.8.1, `-O2`, per-function `-mfp32`). For each candidate
triangle it tests the position against the three edges; when that fails it intersects the move with the plane and tests
again; on success it runs a response block (normalise a slide vector, scale, add into the velocity, store the contact
normal). m2c printed `if (!a || !b || !c) { ...; if (ok) { goto hit; } } else { hit: RESPONSE }`.

The source change, and the measured result before and after (scores, the judge used):

- `-mfp32` (the target never uses odd float registers): 2600 -> 1310.
- The two float zero constants assigned at the top of the loop body (loop.c moves them after the frame addresses, so
  the `mtc1`s sit last in the preheader): -> 870 (`loop_float_literal_inline` finds an equivalent).
- `Tri *tris = gObjTriLists[o->type]; Vert *verts = gObjVertBases[o->type]; tri = &tris[hit.tri];` instead of one
  `type` local with `verts` first: 630 (`shared_index_row_split`).
- RESPONSE written twice, `if (a && b && c) { RESPONSE } else { recompute; if (ok) { RESPONSE } }`: 0, with the
  search's `h = hit` pointer and every `do { } while (0)` around the calls removed (`else_head_goto_copy`, then
  `or_not_arm_swap`). jump2 cross-jumps the copies after allocation, so the output has one block.

Why the copy matters: cse's extended basic block ends at a label, so with one copy the scratch vector's address in
RESPONSE was a fresh pseudo used once, which loop.c's single-use replacement turned into `addiu $a0,$sp,0xc0` where the
target reads the hoisted `$s1`. Each copy instead continues its predecessor's block and shares the pseudo. The copies also
double the references to the slide vector's address, which lifts its allocation priority above the triangle normal's
(the `$s2`/`$s3` swap); an earlier search had faked that with five nested `do { } while (0)`.

Failed experiments that would otherwise be repeated:

Fences around the three plane-hit calls (27 patterns): no change. A block-local pointer to the hit vector: only blocks the
hoist when set before the `absF32` test (a user variable set where the loop may not reach it), and leaves the `addiu`
one row early. Store orders and pointer forms for the contact normal (`move $t0,$v0; addiu $t0,$t0,%lo`): invariant;
the copy fixed it.

What is controlled evidence and what is one function:

One function. prove_chain from the source before the last two edits: 3334 -> 2534 -> 2184 -> 0 with the three families.
