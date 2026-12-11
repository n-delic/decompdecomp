---
title: mesh display list builder texture macros and round
kind: function
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 662-instruction N64 mesh builder in an overlay (SN64 GCC 2.8.1, the flags above, plus `-mno-check-zero-division`
because its `div` has no `break 7`). It walks 0x12-byte faces, skips a face on `flags & 4` or `!(halfword & 0x80)`,
batches F3DEX2 `G_VTX` commands of up to 32 vertices, loads each face's texture (32-bit for one mode, 4-bit with a
TLUT for the other, each with a short path when the size matches the last texture), writes the face's vertices
(fixed-point positions, or float positions rounded) and its `G_TRI2`/`G_TRI1` fan, and ends with
`gSPPopMatrix`, `gSPEndDisplayList`, the last vertex flush and a call. `gfx` and `vtx` live in the frame (0x50/0x54):
the original passed `&gfx`/`&vtx` to static inline helpers.

The source change, and the measured result before and after (scores, the judge used):

- The saved draft (34765) stored the last texture before comparing with it, so the texture code was dead. A rewrite
  with libultra-shaped macros (`SetTile`, `SetTileSize`, `SetTextureImage`, `LoadBlock` with `MIN(lrs, 0x7FF)` and
  `CALC_DXT`, `LoadTLUTCmd`) in `static inline` helpers taking `DLCmd **`/`MeshVtx **`: 12876, then 4406 with the
  libultra `MAX`/`MIN`/`TXL2WORDS` spellings and the texture compare inside the helper.
- F3DEX2's `__gsSP1Triangle_w1f` spelling of `G_TRI1`/`G_TRI2` (the vertex-index order chosen by the flag): 3386
  (6386 in the app, which judges without `-mno-check-zero-division`).
- The vertex loops' trailing `idx++; v++;` moved into the header as `i++, idx++, v++`: 3346 (app 6346). Only that
  order: `i++, v++, idx++` and `idx++, i++, v++` stay at 3386. decomp-repair's `loop_tail_step_run_into_for`
  now offers it.
- What is left: the float loop's `round.w.s` (cc1n64 only emits `trunc.w.s` for a cast and has no round builtin;
  the judge refuses inline asm, so it needs a fixed intrinsic for sn-n64-281, the way `mips_debug_break` serves
  gcc-2.7.2-kmc), and the saved-register order (target: face+6 giv `t9`, gamma table `s0`, batch `s1`, ..., `0xFD10`
  in `fp`; ours gives batch the `t9` and the gamma table `s1`). `alloc_roles.py --whatif` asks for the face pointer's
  priority x0.85 and the spilled last-texture halfword's x1.15.

- Later (2026-12-11, fast judge with `-mno-check-zero-division`), from 3346 to 230, all of it registers but one
  `andi`: the round blocks as `__builtin_sn_round_w_s_to(v->x, p->x);` (finding sn281-round-store-intrinsic; the cast
  form gives 2761); both vertex flushes through one function-level `DLCmd *g; g = batch; Vertex(g, start, count, 0);`
  (CSE keeps the copy of a variable that outlives the block, giving the target's `move $a1,$s1`); the TLUT tail written
  in both size arms of the 4-bit path (2606 -> 1621 once the rest was right: decomp-repair's
  `block_tail_into_if_arms`); `img` kept only in the 32-bit same-size arm and the 4-bit else arm, the other two arms
  indexing `D_8002C1B0[tex]` directly (1621 -> 775); `s16 tex` for the helper's parameter and the outer variable
  (735); the `u8 mode` parameter passed straight to the helper's `s32 mode` (500); the locals in the order
  `s16 lastTex = -1; u8 count = 32; DLCmd *batch = NULL;` (230). Left: the hoisted zero-extension of `mode` keeps an
  `andi` the target lacks, the face pointer in `t7` (target `t8`), the `G_VTX` word's temporaries, and the base-first
  `addu` of the two `img` arms (finding gcc28-pointer-local-address-operand-order).

Failed experiments that would otherwise be repeated:

`u8 mode` as the helper's parameter (frame becomes 0x48, 4257); `s32 mode` (3861); a local `s32 m = mode` (3981);
the last texture through a pointer (6738: `lh` where the target has `lhu; sll; sra`); the TLUT tail duplicated per
arm (7790, not cross-jumped, while the rest of the source was further off: it helped later); `u8`/`u16` texture index (3486-3866); counting faces up (`for (i = 0; i < nfaces; ...)`,
4416); the batch NULL test inside the flush helper (no change); a `long long` union `Gfx` (no change);
`-fno-thread-jumps`/`-fno-inline-functions` (no change), other `-fno-*` flags all worse.

What is controlled evidence and what is one function:

One function. The header-step order is measured on it only; the `round.w.s` limit is a property of cc1n64 (no
pattern emits it from C).
