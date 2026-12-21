---
title: a texture-tile load per siz case and a texture rectangle match only as the SDK's gbi macros; a zero clamp goes before the product that reads its negation (SN GCC 2.7.2)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 textured-rectangle draw (375 instructions) with ten arguments (four float corners, an unused float, the image
address, `s16` width, height, format and size). It returns early when both x or both y corners are negative, sets
dsdx/dtdy to 0.01 for a zero-width span, clips a negative left/top corner to zero while computing the texture offset,
then in `switch (siz)` (cases 1, 2, 3, no default work) writes a whole gDPLoadTextureTile (FD, F5 with tile 7, E6, F4,
E7, F5 with tile 0, F2), and after the switch a gSPTextureRectangle (E4, B4, B3) whose float arguments go to `u32`
(`c.le.s` against 2^31, `sub.s`, `or 0x80000000`). Saved under `sn-n64-272-0004` (best 14315, an m2c draft); it
matched only under `sn-n64-272-0006 -O2`, like its neighbours.

The source change, and the measured result before and after (scores, the judge used):

Plain rewrite from the target with each command as `{ Gfx_ *g = D++; g->w0 = ...; g->w1 = ...; }`: 17325 under
0006 (19877 under 0004). Then:
- `if (y0 < 0.0f) { f32 n = -y0; y0 = 0.0f; t = fh * (n / dy); }` instead of `t = fh * (-y0 / dy); y0 = 0.0f;`:
  17325 -> 15640. With the clamp after the product GCC keeps a second copy of 0.0f; with it first, the zero register
  `t` started in takes `mov.s` before the `div.s` and the product lands in it, as the target shows. Now the
  decomp-repair rule `negated_operand_before_zero_clamp`.
- The commands written as the SDK's macros, defined in the source in gbi.h's own form (`_SHIFTL(v, s, w)` =
  `(u32)(((u32)(v) & ((1 << w) - 1)) << s)`; gDPSetTextureImage, gDPSetTile, gDPNoParam, gDPLoadTileGeneric, and
  gDPLoadTextureTile and gSPTextureRectangle built from them with `pkt` = `D_8004011C++` evaluated at each mention):
  `gDPLoadTextureTile(D++, img, fmt, SIZ, LINEBYTES, w, h, (s16)s, (s16)t, (s16)lrsf, (s16)lrtf)` in each case (line
  bytes 1, 2, 2), and `gSPTextureRectangle(D++, x0 * 4.0f, y0 * 4.0f, x1 * 4.0f, y1 * 4.0f, 0, s * 32.0f, t * 32.0f,
  dsdx * 1024.0f, dtdy * 1024.0f)`: 15640 -> 0. `_SHIFTL`'s `(u32)` of a float is the unsigned conversion the target
  shows; the three identical expansions are what jump2's cross-jumping merges (cases 2 and 3 share all but the two
  command constants; case 1 joins after its line computation). Both edits are needed: macros alone score 2776.

Failed experiments that would otherwise be repeated:

`s = t = 0.0f`, `s = t`, `s` set before `t`: no change (17325). Passing `(s32)t` and `(s32)lrtf` (ult, lrt) instead
of `(s16)`: 1800. Hand-written command records with the ors grouped as the target's instructions: far off whatever
the grouping, since the arms never cross-jump the way the target's do.

What is controlled evidence and what is one function:

One function; the scores are the app's judge (fast_judge, then the exact `compiler_experiments` trial applied with
`suggest`). The zero-clamp rule was checked on this function's C before the fix (2776 -> 0).
