---
title: texrect static screen coordinate locals, and five display-list builders in one SN -O1 region
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

Five small functions from one freshly split region of an N64 racing game, all at their own profile (SN64 GCC 2.7.2,
`-G0 -mips3 -O1 -mgas -meb -mhard-float`; no profile change), all writing display lists through a global cursor:

- a 258-instruction static screen: pipe sync, geometry and render modes, a 4-bit texture block load, four mirrored
  texture rectangles (`E4` / `B4` / `B3` words, Fast3D opcodes) and two fill rectangles, every word a constant;
- a 185-instruction texture-rectangle drawer: `gDPLoadTextureBlock_4b(img, CI, w, h, ...)` (clamp, no masks) and
  `gSPScisTextureRectangle` with `(void *img, s32 x, s16 y, u8 w, u8 h)`;
- a 130-instruction light setup, a 75-instruction frame start that calls three helpers, a 27-instruction record reset.

The source change, and the measured result before and after (scores, the judge used):

- Static screen 685 -> 0: with every word literal, the remaining rows were registers only: the target loads
  `0x00280000` and `0x00480000` (later used alone as a rectangle's low corner and a fill rectangle's `ulx`) early, in
  registers of their own, while the literal source builds them with `lui` at each store. The rectangle words built
  from coordinate locals (`s32 x0 = 32, x1 = 160, x2 = 288, y0 = 0, y1 = 120, y2 = 248;`, the gbi macro's
  `0xE4000000 | (((x1 << 2) & 0xFFF) << 12) | ((y1 << 2) & 0xFFF)`) matched: the tree folder no longer folds the word,
  cse does, and cse keeps each `lui`-sized intermediate in a register that later equal constants reuse. The fill
  rectangles may stay literal. decomp-repair `texrect_coordinate_locals` (child 0 of 2) reaches 0 from the 685 source.
- Texture-rectangle drawer 8335 -> 0 by a rewrite with gbi.h's own `gDPLoadTextureBlock_4b` and
  `gSPScisTextureRectangle` (F3D `G_RDPHALF_1 = 0xB4`), the words stored as `((u32 *)_g)[0]`, not through `Gfx`'s
  struct members (2.7.2 treats in-struct and scalar memory as not aliasing, so the cursor was not re-read: 5860+), and
  each command taking the cursor through a fresh `Gfx **p = &gfxCursor` so `&gfxCursor` is cse'd per extended basic
  block (three `lui; addiu` in the target, one per join). Without the per-command base it was 5460;
  `global_pointer_read_record` reaches 0 from there in one step. `y` is `s16` (the target tests `(s16)y < 0` with
  `sll 16; bgez`, the macro's unsigned `(yl) < 0` on `y << 2`).
- Light setup 150 -> 0: a `s8` store of `0xA0` as `u8` (`constant_store_unsigned`, one step).
- Frame start 5019 -> 0: commands through the cursor base pointer (`command_post_increment`, one step).
- Record reset 200 -> 0: the last byte store is a `u16` (`table_read_width`, one step).

Failed experiments that would otherwise be repeated:

- Static screen: the two shared constants in locals declared at the top (675: they are loaded before everything), or
  assigned just before their first rectangle (closer, still register rows): the coordinates themselves must be locals.
- Texture-rectangle drawer under `gcc-2.7.2-kmc -O1 -g` (the compiler map's range compiler): 5860 against 5460 for the
  function's own SN profile; `-O2` under either is about 11000.

What is controlled evidence and what is one function:

Each result judged with the app's judge-worker (`fast_judge`) and confirmed matched in the app. The coordinate-locals
rule is one function; the three one-step families above are existing ones the autopilot had not applied yet.
