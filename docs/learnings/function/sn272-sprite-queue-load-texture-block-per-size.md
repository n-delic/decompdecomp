---
title: A sprite queue's per-size texture loads are gDPLoadTextureBlock, read as queue[i].member (SN GCC 2.7.2)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float -mno-check-zero-division
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's sprite flush (func_800C7A2C, 560 instructions): a few fixed display-list commands, then a loop over a
queue of 0x14-byte sprite records (`s16 x, y, w, h; s32 img; u8 r, g, b, a, siz, fmt`) that writes `gDPSetPrimColor`,
a texture load chosen by `switch (siz)` with cases 0-3 (compare tree, no jump table), then `gSPTextureRectangle` and a
pipe sync. The target divides with no `break 7` after `div`. Exact under `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb
-mhard-float -mno-check-zero-division`; it had been saved under 0004 (best 36905).

The source change, and the measured result before and after (scores, the judge used):

- Written from the target as the SDK macros, defined in gbi.h form in the source: case 0 `gDPLoadTextureBlock_4b`
  (`CALC_DXT_4b` with `/ 16`, line `((w >> 1) + 7) >> 3`), cases 1-3 `gDPLoadTextureBlock` with the siz's
  LOAD_BLOCK/INCR/SHIFT/BYTES/LINE_BYTES (8b: 2,1,1,1,1; 16b: 2,0,0,2,2; 32b: 3,0,0,4,2), `MIN(lrs, 0x7FF)` and
  `MAX(1, ...)` as gbi writes them. GCC folds `w * 2 / 8` to `w / 4` and `w * 4 / 8` to `w / 2` itself, and merges the
  cases' identical tails (cross-jumping). Each command is its own `pkt = gDrawListWritePtr++` record.
- That plain rewrite with `rec = &queue[i]; rec->x ...`: 15785 under 0004, 5730 under 0006, 2130 under 0006 with
  `-mno-check-zero-division`. The pointer local leaves an `i * 0x14` giv and adds the base inside the loop.
- The members read as `queue[i].x` directly, no local: 0 (loop.c makes one walked pointer, `addiu $t2, $t2, 0x14`).
  decomp-repair's `indexed_element_pointer_inline` makes this edit (prove_chain: 2130 -> 0 in one step).

Failed experiments that would otherwise be repeated:

- A pointer walked beside the counter (`rec = queue; ...; i++, rec++`): 7040, worse; loop.c splits it into two givs
  (`rec` and `rec + 2`).
- `-O1` under either build: 47876.

What is controlled evidence and what is one function:

One function, exact; the profile change applied through an exact `compiler_experiments` trial. The app's profile probe
offered only the saved build (0004) with `-mno-check-zero-division`; it now offers the other SN 2.7.2 builds with it too.
