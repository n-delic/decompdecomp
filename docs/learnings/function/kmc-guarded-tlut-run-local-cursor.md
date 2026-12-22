---
title: A guarded TLUT load on a `Gfx **` cursor is gDPLoadTLUT's six packets on a local read before the guard; the GBI family skips it because m2c's cursor read sits above the `if` (3530 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 57-instruction N64 leaf (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's default profile) that takes a
`Gfx **` cursor and a palette record. It loads the record's TLUT address (`+0x14`), compares it with a cached global and
tests a flag word; when either says so it appends a TLUT load and stores the address into the cache. The words are
libultra's `gDPLoadTLUT`: `0xFD100000` plus the address (SetTextureImage, RGBA 16-bit, width 1), `0xE8` (TileSync),
`0xF5000100 | first` and `0x07000000` (SetTile, tmem 256 + the record's first index, tile 7), `0xE6` (LoadSync), `0xF0`
and `0x07000000 | ((last - first) & 0x3FF) << 14` (LoadTLUT), `0xE7` (PipeSync). The target reads the cursor
(`lw $t2, 0($t4)`) before the guard's `bne`, computes all six packet addresses ahead (`addiu $t2, 8` / `move` pairs) and
writes the cached global between the first packet's two words.

The source change, and the measured result before and after (scores, the judge used):

- Saved best (m2c's draft with copy scaffolding): 3530; m2c's plain draft 3725.
- Written by hand, first compile 0 (fast_judge, then the app's `compile_and_diff`: matched, linked bytes identical):
  `tlut = arg1->tlut; gfx = *arg0;` before `if (tlut != D_80142780 || *(s32 *)(D_800200D8 + 4) != 0)`, then six
  `{ Gfx *_g = gfx++; _g->w0 = ..; _g->w1 = ..; }` blocks with `D_80142780 = tlut;` after the first, and `*arg0 = gfx;`.
  The SetTile word as `0xF5000000 | ((0x100 + first) & 0x1FF)` (the macro's form) or `0xF5000100 | first`: 0 both.
- What mattered, each measured from the match: the first packet written `gfx->w0 = ..; gfx->w1 = ..; gfx++;` instead of a
  block-scoped `_g` copy, 2400; the address read in the condition and the store instead of a local read first, 625.
- The library: no gbi or cursor family makes a child on the saved best or the draft (`prove_chain --list`), and
  `decomprepair.gbi_macro_commands.variants` returns none. Reduced in Python: a two-packet m2c run gives three children,
  and none once the cursor read (`temp = gCur;` or `temp = *arg0;`) sits one line above an `if (..) {` (or a bare `{`)
  that holds the stores and the write-back; `plan()` wants the read at the run's own depth. Moving the read into the
  `if` by hand lets `gbi_macro_param_cursor` fire (1670); keeping `D_80142780 = temp_a2;` after the first packet instead
  of above the run, 1025; and the cursor read back before the guard, 225 (that alone 345); m2c's copy scaffolding
  stripped, 0. Queued for a builder as repair request 1797952352-3af8 (plan a run whose cursor read is above its guard,
  keep interleaved statements in place); the sibling request 1797896286-21e1 is the same module missing another TLUT run
  in this game (docs/learnings/function/tlut-load-macros-pointer-word-store.md).

Failed experiments that would otherwise be repeated:

Earlier agents' pointer `g++` version scored 3550 and an indexed version 5285; both wrote the packets without the
block-scoped `_g` copies.

What is controlled evidence and what is one function:

One function. The reduction of `gbi_macro_commands` (the read above a block declines the run) is controlled: the same
two-packet run with and without the enclosing block.
