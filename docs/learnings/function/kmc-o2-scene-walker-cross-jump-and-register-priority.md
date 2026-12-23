---
title: A recursive display-list walker: per-arm call tests against cross-jumping, a surviving frame store, and two register-priority steps (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's scene-graph walker, 503 instructions, built with the game's KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2` (its own profile; no change). It walks 0x38-byte nodes (`flags`, a body with a 3x3
rotation and a position, `scale`, `child`, `next[2]`), pushes a matrix per node (`0xDA380000 | (push ^ 1)`), opens a
sub-display list for culled nodes (`0xDE`, a vertex load, `gSPCullDisplayList`), calls the object drawer, recurses
into the child with eight arguments, closes the sub-list (`0xDF`) or rewinds it, and pops the matrix (`0xD8380002`).
The address-taken `gfx` cursor lives at `0x20($sp)`. The saved best was m2c's draft at 17305: it had lost the stack
arguments of both calls (the recursion takes 8, the drawer 6) and turned `p->pal != NULL ? p->pal : arg6` into an
empty `if`.

The source change, and the measured result before and after (scores, the judge used):

Scores from `fast_judge.py` (the app's judge); 5330, 1070, 330 and 90 were also recorded by `compile_and_diff`, and the
final 0 by it.

- A typed rewrite from the target, F3DEX2 packets as `{ Gfx *g = gfx++; g->w0 = ..; g->w1 = ..; }`: 17305 -> 5390.
- Three `packRacerMatrix` calls (different matrix argument) and one `packRacerTransform` in an if/else chain, then
  `if (ok == 0) goto next;`: jump2's cross-jumping merged the three calls' identical tails (`a2 += 0x24`, the stack
  argument, `jal`, the `v0` copy); the target has three full sequences. Each call tested in place,
  `if (!packRacerMatrix(..)) goto next;`: 5390 -> 3990.
- The identity test (`pos == 0`, diagonal == 1, flags, depth) with the matrix in the *then* arm, as `||` of `!=`:
  the target's `sltu; sltiu; or; bnez` comes only from `(flags & K) || depth == 0`; with the previous step 3040.
- The sibling scan as a goto loop inside the outer `for (;;)` (`next: if (n->next[v] < 0) break; n = ..;
  if (a7 && G && !(n->flags & K)) goto next;`): a `do .. while` is a loop to loop.c, which hoists the load of `G`;
  the target reloads it each pass. 3040 -> 1930.
- `g->w1 = (u32) M++;` as `g->w1 = (u32) M;` and `M++;` after the packet: 1930 -> 1690.
- Two global resets written after `ret = gfx; gfx = sub;`, not before the packet: 2.7.2's flow.c deletes a store to
  memory when the next memory operation is a store to the same address (`last_mem_set`); the target keeps `gfx = sub`
  before the next `gfx++`, so something touched memory between them. sched2 then moves the resets up. 1690 -> 1430.
- The box radius from two s16 vertex maxima as an inline `vec2Length(MAX(v[7].x, v[0].x), MAX(v[7].z, v[0].z))`: the
  target's `lhu` and `sll/sra 16` before `cvt.s.w` is a HImode conditional value, not a promoted `s16` local (which
  loads with `lh`). 1430 -> 1070, then the MAX operands the other way round 730.
- `if (child >= 0 || !(flags & hidden)) { BODY } else { push = 0; }` for `if (child < 0 && hidden) { push = 0; goto
  child; }`: the target's `bnel` to the child code with `push = 0` stolen into the slot; the goto form gives
  `beqz; nop; j`. 730 -> 330.
- A second copy loop reusing the inner counter `j` of the scale loops above it (its counter is in the inner counter's
  register): 330 -> 240.
- `gfx = ret - 1;` as `ret--; gfx = ret;` (one more reference: global.c's priority is
  `floor_log2(refs) * refs / live`, refs counted twice inside the loop): the cursor's saved register moves ahead of
  the view index's, 240 -> 90 (decomp-repair rule `pointer_copy_minus_one_step`).
- `if (flags & 0x80) { push = 0; } else if (MATRIX TEST) { .. } else { push = 0; }` as
  `if (!(flags & 0x80) && (MATRIX TEST)) { .. } else { push = 0; }`: one set of `push` fewer puts it below `depth`;
  reorg still fills both branch-likely slots from the one arm, and for the first test also skips the arm's redundant
  reload of `flags` (its `bnel` lands after the load). 90 -> 0 (rule `shared_reset_else_if_fold`).

Failed experiments that would otherwise be repeated:

- `!((flags & K) || depth == 0)` with the matrix in the else arm, and `if (child < 0) { if (hidden) .. }` nesting:
  identical code to the plain forms.
- `g->w1 = (u32) M++;` with the w1 store written first: 2695 (worse than 1930).
- `ret` and `sub` assignment orders in the sub-list block (`gfx = sub = G`, `sub` read before the packet): no change
  or 995; the `if (count != 0)` arm first: 1155.
- `prove_chain --families all` from 240: run_weight_scope (215) and loop_step_slide (100), never the two
  priority steps.

What is controlled evidence and what is one function:

One function. The flow.c dead-store rule (`insn_dead_p` with `last_mem_set`, reset by any memory reference) and
cross-jumping in the post-reload jump pass are read from the compiler's source and confirmed by the dumps
(`passes.py`: the `gfx = sub` store is present in `.cse2` and gone in `.flow`). The two rules were checked to
reproduce the hand steps byte for byte from the source before each (decomp-repair #4877); the other steps are on the
repair list (1798000722-ce58).
