---
title: quad emit matrix hoist pointer local
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 3719-instruction quad-drawing routine of an N64 game (frame 0x228), SN GCC 2.7.2 with
`-G0 -mips3 -O2 -mgas -meb -mhard-float`. Three paths share one shape: per quad, set a matrix
(`func_800151C0`/`func_80015234` on `D_80092E50[mesh->id / 100]`), transform vertices through a global
`s32 [4][4]` matrix into a screen-space buffer (`(row . v) / 4096 + translation`, through two stack `SV`
struct copies as in the matched neighbour that transforms one vertex), then the bucket/GPU-word emit code of a
matched neighbour plus four 8-halfword vertex records. The whole function was rewritten from the 303719 draft
with macros for the transform (`XF`), the matrix set (`SETMTX`) and the emit (`EMIT`, `PUTV`); the boundary
was right.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`fast_judge`, then `setup.py try`), each step from the previous:

- Typed rewrite with block-local struct copies and separate `d++;` statements after each transform: 117465.
- The vertex read in the five path-C loops, `XF(d, D_80091BE0[obj->unk30 + q->v[0].x]->v[q->v[0].y])`, read
  through the `SV *v` the path-A loops already walk: `v = D_80091BE0[...]->v + q->v[0].y; XF(d, *v)`: 6109.
  Before it every loop hoisted the matrix's translation address `+0x30` and not `+0x28`; after it, the
  target's set (`+4 .. +0x28`, translation read symbolically). Hypothesis, not confirmed in loop.c: the
  element address as its own statement changes the movable scan's insn count and candidate order, which moves
  where `threshold -= 3` stops hoisting. Now the `member_subscript_pointer_local` repair family.
- `u8 clut` (set from `q->c3[3] & 0x1F`, used as a table subscript) declared `s16` (or `u16`): the target's
  `andi 0x1F; andi 0xFF` and its register choice in all six emit copies: 1994 (with the next step).
  Now the `byte_mask_local_halfword` repair family. `s32 clut` changed nothing.
- `[7] = ((bb) << 8) + (aa)` instead of `(aa) + ((bb) << 8)` in the vertex record macro: part of 1994 above.
- Loop tails: `d += 2; v++; q++;` instead of `q++; v++;` order (path A/B), `d++; q++;` (path C emit): 184.
- Path C's emit assigns corner D's `x3, y3` before corner C's `x2, y2` (a second copy of the macro): 60.
- `d++;` before `q++;` in the three path-C precompute loops (giv init order): 0, matched.

Failed experiments that would otherwise be repeated:

- `XF(d++, ...)` made copies of the pointer; separate `d++;` statements give the target's two givs.
- `u16` for the texture coordinate locals made unsigned divisions (`srl`); `s16`/`s32` keep the signed bias.
- The judge's diff aligner scored a structurally better candidate higher (139185 vs 51414) because it read
  whole blocks as reordered; comparing chunk by chunk (split at calls and branches) was the reliable measure.

What is controlled evidence and what is one function:

One function. The pointer-local and the halfword-local steps were each measured alone on the same source,
so their effect on this function is controlled; the loop.c explanation is a hypothesis.
