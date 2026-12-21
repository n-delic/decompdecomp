---
title: A palette loader's two TLUT runs: the SDK's gDPLoadTLUT macros, which the GBI family skipped for m2c's pointer-typed word store (20 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 149-instruction N64 palette loader (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) that does nothing when its argument
equals a cached pointer. Otherwise one arm appends a 256-entry TLUT load to a global display-list cursor, another a
16-entry load whose SetTile `tmem` adds `(pal & 0xF) * 16`, and a third a prim and env colour pair read from the
argument's bytes. The words give the commands away: `0xFD100000` plus the address (SetTextureImage, RGBA 16-bit, width 1),
`0xE8` (TileSync), `0xF5000100` and `0x07000000` (SetTile, tmem 256, tile 7), `0xE6` (LoadSync), `0xF0` and `0x073FC000`
or `0x0703C000` (LoadTLUT of 255 or 15 entries) and `0xE7` (PipeSync): libultra's `gDPLoadTLUT_pal256(pkt, dram)` and
`gDPLoadTLUT_pal16(pkt, pal, dram)`.

The source change, and the measured result before and after (scores, the judge used):

- Saved best (m2c's draft with the prim/env block already written as macros): 20. Two store rows: the target stores
  `+0xC = 0` before `+0x10 = 0xF5000100`. Putting the m2c statements in that order gives the store order but swaps the
  two hoisted constants' registers (`0xF5000100` in `$a1`, `0x073FC000` in `$a0`): 30. Local-alloc ranks both 2-reference
  constants by live length after sched1 (30 against 29 insns), and the m2c order makes `0xF5000100` the longer-lived.
- Both runs written as `gDPLoadTLUT_pal256(gfxDLPtr++, arg0);` and `gDPLoadTLUT_pal16(gfxDLPtr++, arg3, arg0);`, with the
  gbi.h definitions (each command sets `w0`, then `w1`, through its own `Gfx *_g = (Gfx *)(pkt)`): 0 (fast_judge, then the
  app's `compile_and_diff`: matched, linked bytes identical). The macro's statement order gives the store order and the
  constants' live lengths together. No source shape of the raw stores did both.
- The composite macro is the six single commands on `gfxDLPtr++`, so `gbi_macro_commands` could have written it. It
  made no child on the saved best: its word-store pattern takes only `M2C_FIELD(p, s32 *, off)` / `u32 *`, and m2c
  wrote the image address as `M2C_FIELD(temp_v0, M2C_UNK **, 4) = arg0;`, which hides the whole run. With only that
  store retyped (`M2C_FIELD(temp_v0, s32 *, 4) = (s32) arg0;`, still 20), the module's `gbi_macro_commands`,
  `gbi_raw_commands` and one `gbi_macro_run` child are each 0. Queued for a builder as repair request 1797896286-21e1 (read
  a pointer-typed word store as a word).

Failed experiments that would otherwise be repeated:

Earlier agents' notes: constant locals at the start of the block or the function (880), a comma expression for the store
order, and `k1`/`k2` constant locals all left the registers swapped. A grid of the four stores at `+0xC`, `+0x10`, `+0x1C`
and `+0x24` (24 orders) found nothing below 20.

What is controlled evidence and what is one function:

One function. The exact score is verified twice, by the isolated judge and by the app. The register explanation (live
lengths 30/29 in the `.lreg` dump of the m2c order) is read from the dumps of this one compile.
