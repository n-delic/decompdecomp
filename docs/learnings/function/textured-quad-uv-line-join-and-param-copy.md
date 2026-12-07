---
title: A flat-shaded textured quad builder: one packet pointer per command, a per-loop pack local, two float steps on one line, no parameter copy (6240 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 display-list builder (332 instructions) for one flat-coloured textured quad: one colour from three bytes, the
render mode set through a call in each arm of a flag test, four `0x0210xxxx` colour commands, a loop of four
`0x0214xxxx` texture-coordinate commands (`u = byte / 255 * scale - 0.5) * 32` per vertex), then a `0x06` two-triangle
command; a second path (33+ vertices) loads the vertices first. Two matched siblings in the same file (a shaded quad
and a textured triangle) were the template. The m2c draft's best was 6240.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge-worker), each step submitted with `setup.py try`:
1. Plain C from the target in the siblings' style (struct `QuadFlat { u32 flags; u16 idx[4]; u8 rgb[4]; u32 pad;
   u8 uv[4][2]; }`, `for` loops, the colour packed in three statements): 6240 -> 4915.
2. Packet stores in `w0`, `w1` order: 4915 -> 3345. Then the render-mode call in each arm (the else arm's
   `color |= 0xFF` after the call), not one call after the join: 3345 -> 2525 (the target's `j` slot holds the
   `move $a0` of the call that cross-jumping merged).
3. One `Gfx *` local per command instead of one `p` reused twelve times (one multi-set global pseudo): 2525 -> 1295.
4. `ui |= vi & 0xFFFF; q->w1 = ui;` (the `or` writes the shifted `u` register) and a `quad = quadIn;` copy:
   1295 -> 750. `ui` block-scoped per loop, `vi` function-wide (the sibling's split): 750 -> 205 (after fixing an
   unfaithful renaming slip that stored the vertex loads through another packet's pointer, 680 -> 280).
5. `u = u - 0.5f; u = u * 32.0f;` and the `v` pair each on ONE source line in the second loop (the first loop keeps
   them on separate lines): 205 -> 105. Under `-g` every source line gets a line note, and the assembler put a
   hazard `nop` between the two-line `sub.s $f4` / `mul.s $f4, $f4, $f6`; on one line there is none (the loop is one
   instruction shorter, so its `bnez` offset changed too). The matched sibling has exactly that layout.
   decomp-repair `debug_self_update_line_join` offers it.
6. No `obj = objIn;` copy (the object parameter used directly): 105 -> 0. With the copy the object pointer took
   `$a2` ahead of the hoisted `0x03000000` constant; without it, `$t0`, as in the target.

Failed experiments that would otherwise be repeated:

- With the earlier per-loop `ui, vi` scoping, dropping the `obj` copy changed nothing (680); it only paid off once `vi`
  was function-wide. Re-test a reverted edit after later edits.
- Respelling the vertex-load loop (`idx` as u16/u32/s32, function-level `nx`/`idx`, `0x03000000 + idx * 16`): all
  compiled identically (105).

What is controlled evidence and what is one function:

One function. The line-layout nop (step 5) is the controlled part: the same source with only the line breaks changed
moves exactly that `nop` and the loop branch.
