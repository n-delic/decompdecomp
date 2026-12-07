---
title: sprite quad display list builder
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An 839-instruction N64 sprite pass, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. It opens a heap region, writes six
setup commands through the global display-list cursor, then walks a linked list of sprite objects. Each object (flags
halfword at 0x158) fills the four vertices of the current slot (`Vtx[2][4]` at 0x08, `Mtx[2]` at 0x88): either a flat
coloured quad (colours `(c * alpha) >> 7` clamped, z the smaller of `-(s32)obj->z` and `-depth`) or a textured one
(colour as in its sibling, the texture-rectangle builder; offsets scaled by the object's scale; texture coordinates from
the texture's size; a frustum-near test on z), builds a matrix (identity, roll, `guMtxF2L`), rebuilds the object's own
display list when both 0x300 bits are set, and then emits `gSPSegment` 3 and 4 and a `gSPDisplayList` for it. The saved
best was the m2c draft at 37319.

The source change, and the measured result before and after (scores, the judge used):

All scores from `fast_judge.py` (the app's judge-worker), each step confirmed with `compile_and_diff`.

- Rewritten on typed structs (the sibling's object and texture records, plus the vertex and matrix arrays) with one
  `CMD(pkt, w0, w1)` macro and `gfx++` per command: 37319 -> 5510.
- The colour alpha a `u8` local read once (`andi` on the multiply operand), the positions computed from two float
  locals before the z work, `z = obj->z; fz = -z;` and `z = obj->z; z = -z;` (the trunc lands in z's own register):
  5510 -> 3065.
- `extern volatile s32 gDlCurrentSlot;`: the segment block reads the slot three times (shift mask, vertex address,
  matrix address), all scheduled above the flags store. A plain extern is read once: 2600 -> 1580.
- The sprite list read in the `for` initialiser after the setup commands (the scheduler lifts it above their stores):
  1580 -> 1290.
- The flat quad's z chosen into an `s32` temporary then copied (`zt = (fd < fz) ? fd : fz; z = zt;`): the target's
  `trunc; mfc1 $v1; move $s0, $v1` in both arms. The `if`/`else` and the plain ternary into z both drop the move:
  1290 -> 950.
- The textured offsets written as a whole expression per arm, `if (flags & 8) { fx = -((w - offX) * sx); } else
  { fx = -(offX * sx); }`, not `d = ...` per arm and `fx = -(d * sx)` after: cross-jumping merges the conversion and
  multiply, but the `lwc1` of the scale stays in each arm (the target's `j` delay slot and fall-through). 950 -> 450
  (ternary inside the expression) -> 130 (per-arm statements). Now the decomp-repair family `arm_value_use_inline`.
- One `s16 a` alpha local for both paths instead of a second local for the flat quad: its doubled references raise its
  global.c priority above the blue channel's, so alpha takes `$v1` and blue `$a0` as in the target: 130 -> 0.

Failed experiments that would otherwise be repeated:

- Declaration order of the colour locals (six orders): no change; the allocation comes from reference counts.
- Separate float locals for the flat path (`cx`, `cy`, `cz`, `cd`): 3065 -> 4990; only z's float needs its own local.
- The segment block written with a raw `gfx` pointer in the m2c draft's store order, or the flags update moved after the
  commands: 3725-4280 against 2600 for the plain macro order; volatile was the missing piece.
- Shared alpha as `u8` (200), `s32` (360) or with `al` widened (345-400).

What is controlled evidence and what is one function:

One function. The volatile slot and the per-arm expression are reproducible source/codegen relations (each step was
judged alone against its parent); the alpha type and sharing are this function's allocation.
