---
title: Two bit clears written as one mask chain fold into one constant under old_agbcc
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 120-instruction GBA movement update (old_agbcc -mthumb-interwork -O2). Its m2c draft wrote two bit clears of one
flag word as `F = (s32) (F & ~0x10 & ~8);`, which old_agbcc folds into one constant (`movs r1,#0x19; rsbs; ands`).
The target has `movs r1,#0x11; rsbs; ands r0,r1; adds r1,#8; ands r0,r1`: two statements, `F &= ~0x10; F &= ~8;`,
the second mask made by adding to the first. With both such chains split the draft judges 0 (from 720); either one
alone 370. decomp-repair rule `thumb_double_mask_split` (PR 4957) does it.

A typed rewrite was also exact, with the flag byte tested by shifts (`(o->flags << 31) != 0`,
`(s32)(o->flags << 27) < 0`) and one clear written `{ s32 m = -0x11; m &= o->flags; o->flags = m; }`. Writing the
flags as one-bit bit fields (signed or unsigned) tested them with `ands` instead, not the target's shifts.

One function; no controlled test.
