---
title: A display-list builder: cursor macro writes, global stores beside their command, a wide literal named for spill-slot order (6945 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 490-instruction N64 display-list builder under KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`: it allocates a
command buffer into an object's field, writes RDP/RSP commands through a cursor whose address goes to a draw-pass
callee (`drawModelPass(pass, obj, buf, &gfx, a, b)`, so the cursor lives in a stack slot), and repeats the whole run
for a second cursor when a flag is set. The constant `0x80008000` (a texture command's w1) appears in both runs.

The source change, and the measured result before and after (scores, the judge used, `fast_judge` = the app's judge):

1. m2c draft (gotos, `unset_v0` for the allocator's result): 6945.
2. Plain C with a `Gfx { u32 w0, w1; }` cursor and words stored then `gfx++`: 13221 (worse). Writing every command
   as the GBI macro shape `{ Gfx *_g = gfx++; _g->w0 = A; _g->w1 = B; }` (cursor bumped and stored before the words):
   4831. The target stores the new cursor to its slot before the command words: that is the macro's order.
3. `gfx = obj->dl = allocChunkData(...)` instead of a pointer local `p`: 4461 (the target keeps `$v0`).
4. `0x01000000 | ((n & 0xFF) << 12) | ((n & 0x7F) << 1)` (gSPVertex's operand order): 3431.
5. The final size `(((s32)gfx - (s32)obj->dl) >> 3) * 8` (target `sra 3; sll 3`; `(gfx - obj->dl) * 8` folds): 3171.
6. `gLastRenderMode = table[0];` written right after the SetRenderMode command that reads `table[0] | table[1]`,
   and `gRenderModeIndex = 0;` just before the draw call: 3171 -> 35. Written together before the call, the
   `table[0]` reload sat late; the target reloads it right after the command store.
7. Spill-slot order: `0x80008000` is CSE'd into one pseudo spilled across the calls, at `0x34($sp)` where the target
   has `0x2C`, swapped with the spilled `both` flag. Naming it, `u32 tex;` declared before `s32 both;` and
   `tex = 0x80008000;` set before the first use: 35 -> 30 (declared at the top or set at entry: 829).
   decomp-repair family `repeated_wide_literal_spill_local` makes this child.
8. `prove_chain --families all`: `entry_parameter_copy` (`obj = obj_in;`) fixed the prologue's `move $s6,$a1`
   before `move $s0,$a0`: 30 -> 0.

Failed experiments that would otherwise be repeated:

- `tex = 0x80008000;` at function entry (before or after `n = 1;`): 829, the constant is loaded early.
- Words stored then `gfx++` (not the macro order): 13221.

What is controlled evidence and what is one function:

One function, each step judged with the app's judge; step 7's slot swap is reproducible by moving the declaration.
