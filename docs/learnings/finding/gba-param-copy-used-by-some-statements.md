---
title: GBA object init uses a copy of its parameter for only some statements
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
An object-init function (102 instructions) of a GBA game, `old_agbcc -mthumb-interwork -O2`. The target's prologue
copies the parameter twice (`adds r4, r0; adds r5, r4`), and two stores late in the function go through the second
register.

The source change, and the measured result before and after (scores, the judge used):
The source keeps `Obj *obj = arg0;` and uses it for SOME member statements only: the switch's default arm and the last
store; everything else is `arg0->`. App judge: all through `arg0` 615; copy in the default arm only 35; copy in the last
store only 235; both 0 (matched). The rest of the source: a typed record with a 1-bit flag field, a `switch` on a `u32`
kind (an `s32` kind gives `bgt` for the target's `bhi`), and a `static inline` setter taking `u8` for one byte store
(a direct store: 210). `s16` or `s32` for the animation id, and an inline or direct handle allocation, made no
difference.

Failed experiments that would otherwise be repeated:
`prove_chain --families all` stops at 35 from the near miss and finds nothing from the m2c best (1665).

What is controlled evidence and what is one function:
The scores above are single edits of one exact source on one function.
