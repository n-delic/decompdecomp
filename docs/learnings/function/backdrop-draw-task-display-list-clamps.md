---
title: An 815-instruction backdrop draw task 48825 -> 0: typed node, shift-spelled clamps, per-arm end of list
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 backdrop draw task (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, 815 instructions, the project's own
profile): a display-list prologue through a global write pointer, then a walk of a node list that writes each node's
display list (two `gSPDisplayList`s, a texture word, one of two geometry modes), four vertices (either each node point
transformed and colour-clamped in a 4-iteration loop, or one colour and a quad built from a texture's size and offsets,
then a yaw or roll matrix and `transformVtxByMatrix`), `gSPVertex`, `gSP2Triangles` and `gSPEndDisplayList`. The saved
best was the m2c draft at 48825 (16 autopilot attempts).

The source change, and the measured result before and after (scores, the judge used):

All scores are `fast_judge.py` (the app's judge-worker), confirmed with `compile_and_diff`.
1. A rewrite from the draft with real types: a node struct (`next`, `Gfx *dl[3]`, `Vtx vtx[2][4]` at 0x10 then 0xC
   padding, a `{u8 bank; u8 sub; u16 idx}` reference union at 0x9C and 0x120, `Vec3 pos[4]` at 0xA4, scale X/Y and an
   angle at 0xE0, `{a,r,g,b}` colours at 0x10C, `u16 flags` at 0x124), a texture entry record, `Vtx`, and every Gfx
   write as the libultra macro form `{ Gfx *_g = (Gfx *)(pkt); _g->w0 = a; _g->w1 = b; }` with `pkt` = `dl++` or
   `gDlWritePtr++`: 48825 -> 33809. The padding after `vtx` (0x90 -> 0x9C) was the first fix: 28344.
2. In the 0x400 and non-0x400 quads, one set of `x0, y0, z0` floats across both arms (the target keeps "y" in `$f4` and
   "z" in `$f6` in both): 26006.
3. The clamps: `r = c * 2; if (c * 2 >= 0x100) r = 0xFF;` with `r` a `u8` and the kept value spelled `c << 1`
   (`u8 r; r = c << 1; if (c * 2 >= 0x100) r = 0xFF;`), and the product form through a temporary
   (`t = (c * a) >> 6; r = t; if (t >= 0x100) r = 0xFF;`): 28970 (as a `CLAMP` ternary) / 24000 (s32) -> 22220 (u8)
   -> 20155 (shift spelling). decomp-repair `clamp_assign_shift` writes the shift.
4. The colour loop indexed (`vtx[i].ob[0]`, `node->col[i].r`, `&node->pos[i]`) instead of walking `v++`/`c++`
   pointers: the target's `$s0 = node + 4i` and `$s6 = 0xA4 + 12i` gives come from the index form. 16457.
5. Statement order in the eight five-line texture-coordinate blocks (two `-16` stores, two `(w - 0.5f) * 32.0f`
   stores, the `x0`/`y0` product): `grid.py` per block, in source order, each block's best fed to the next. The
   product first, then the coordinate it shares a load with, is what every block wanted: 16187 -> 2415.
6. `gSPEndDisplayList(dl++)` written at the end of both arms of the `flags & 0x80` test rather than once after it:
   cross-jumping merges the tails again, and the triangle's pointer (`move $v1,$s5`, never incremented) is reused for the
   end command (`addiu $v1,$v1,8`): 2415 -> 110. `prove_chain.py --families all` finds this from 2415
   (`chain_prefix_run_into_arms`).
7. The quad's "z" assigned directly in the 0x400 arm instead of `z0 = y0; y0 = 0.0f;` (a copy left a `mov.s`): 110 -> 0.
   `prove_chain` finds it from 110 (`join_store_into_leaves`).

Failed experiments that would otherwise be repeated:

- A function-wide `Gfx *gp` for every display-list command (`gp = dl++; gp->w0 = ...`): 16457 -> 17652; only the end
  command written in each arm (step 6) gives the target's tail.
- `CLAMP(x) ((x) >= 0x100 ? 0xFF : (x))`: cse shares one product, worse than the `if` form.
- `r = c * 2; if (c + c >= 0x100)` and `> 0xFF`: no change from the shared product (21795).

What is controlled evidence and what is one function:

One function, exact (`compile_and_diff` says byte-identical). Steps 6 and 7 are reproduced by existing library families
from the intermediate sources; step 3 is the one the library lacked (`clamp_assign_shift`), step 5 is a statement-order
grid the permuter's reorder lanes cover only one move at a time.
