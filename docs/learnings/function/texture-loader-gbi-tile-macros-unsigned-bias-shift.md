---
title: texture loader gbi tile macros unsigned bias shift
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 texture-load display-list builder (592 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, an
8-byte frame saving only `s0`): `(TexInfo *, image, Gfx *)`, a pipe sync, a TLUT mode switch on `flags & 0x70`
(`E3001001`, Fast3D `G_TT_RGBA16 = 2 << 14`), a row-alignment switch on `flags & 3`, popcount/log2 loops for the wrap
masks, then a block load (`gDPLoadTextureBlock` 8b/16b, `_4b`) when the row is a whole number of 64-bit words, else a
tile load (`gDPLoadTextureTile` 8b/16b, `_4b`, no masks), and `gSPEndDisplayList`. Every command is a stock gbi.h
macro on `gfx++`.

The source change, and the measured result before and after (scores, the judge used):

- m2c draft 40010 -> 37305: the whole body rewritten with gbi.h's own macros (copied into the candidate).
- 36450: TLUT command as literal `0xE3001001` / `2 << 14`; `u32 flags` (the `& 0x70` switch is `sltiu`).
- 6510: the tile-load arms read the width and height once (`lrs = info->width - 1; lrt = info->height - 1;` at the top
  of each arm; the macros take `lrs`/`lrt`); the block-load arms keep `info->width` (the target reloads it after stores).
  The wrap-mask loops are `v = info->width; while ((v >>= 1) != 0) masks++;` (target `sra`).
- 225: the tile arms pass `info->width, info->height` as the width/height arguments (CSE'd with `lrs`'s load).
- 25: the 4b tile macro's image width `(((width) + 1) >> 1)` -> `((u32)((width) + 1) >> 1)`: the target's `srl`.
  decomp-repair family `unsigned_bias_shift_operand` (#2767) finds this from the 225 source (child 5 of 12).
- 0: the app's own local repairs reused `v` for the row-alignment value (`line`), an existing shared-local family.

Failed experiments that would otherwise be repeated:

`line` as u8/u16/s16 (220), moving its declaration, `line % 8`, `!(line & 7)`: all unchanged at 25.

What is controlled evidence and what is one function:

One function; judged with the app's judge-worker (fast_judge) and confirmed matched in the app.
