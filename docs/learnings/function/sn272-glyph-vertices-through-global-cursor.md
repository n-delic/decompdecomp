---
title: A glyph drawer's vertex records go through the global cursor, its Gfx packets through block locals (SN GCC 2.7.2)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float -mno-check-zero-division
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 204-instruction N64 glyph drawer called by two text routines, `(Font *font, u8 c, s16 x, s16 y, s16 z)`.
It writes four 16-byte vertex records through a global vertex cursor, then a hand-expanded
`gDPLoadTextureBlock_4b` (SetTextureImage, SetTile, LoadSync, LoadBlock, PipeSync, SetTile, SetTileSize), an F3DEX
`gSPVertex` of 32 vertices every 32nd glyph and one `G_TRI2`, all through a global display-list cursor. The function
was saved under `sn-n64-272-0004` (best 8125, a scrambled draft); a plain rewrite matched under `sn-n64-272-0006`
with `-mno-check-zero-division` (the target's `div` has no `break 7` check).

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge-worker (`fast_judge.Judge`) under the matching profile, each edit reverted alone
from the exact source:
- Vertex records written through the global, `G->x = x; G->y = y; G->z = z; G->s = 0; G->t = 0; G++;`, not
  `{ Vtx *v = G++; v->x = x; ... }`: 2015 with the local. The target loads the cursor once and stores each record's
  first field as `0x10/0x20/0x30($v1)` off that one load. The Gfx packets in the same function *do* match as
  `{ Gfx *g = G++; g->w0 = ...; g->w1 = ...; }` (decompdecomp#7542's habit).
- `CALC_DXT_4b` as libultra spells it, `MAX(1, w / 16)` written `(1 > w / 16 ? 1 : w / 16)` with `/ 16` on the
  `u16` width: `>> 4` scores 1250, and `(w >> 4) > 1 ? (w >> 4) : 1` (an `sltiu`) 5440 against 4370 at the rewrite
  stage. The target's shape (`beqz` twice, `0x800` with no divide in the zero arm) comes from the macro's form.
- `gSPVertex`'s address as `(Vtx *) &buf[gMatrixBufferIndex * 0x9600] + cursor`: 625 as `&buf[idx * 0x9600 +
  cursor * 16]`.
- `G_TRI2`'s first word with the opcode OR'd last, `(tri bits) | 0xB1000000`: 750 with it first.

Failed experiments that would otherwise be repeated:

`v[0..3]` indexed from one local with the cursor stored as `&v[k + 1]` after each record: 5965. A `Vtx *v = G;
...; G = v + 1;` block per record scores the same as the through-global form (2355 at that stage), so the local
`v = G++` post-increment is what breaks it. The scrambled saved best tuned under 0004 never got below 8125.

What is controlled evidence and what is one function:

One function, matched (decompdecomp app judge, 0). Repair request 1797888643-983e (`record_cursor_through_global`).
