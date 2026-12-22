---
title: A tile width written as (s + w - 1) - s + 1 leaves the frame slot an unused array was faking (SN GCC 2.7.2 build 0006)
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Two N64 image blitters in one game (about 300 and 600 instructions; SN GCC 2.7.2 build 0006, `-G0 -mips3 -mgp32
-mfp32 -O2`) that build `gDPSetTile` and texture-rectangle words by hand from an image record (`s`, `w`, ... fields).
Their best sources declared an unused `s32 unused[2];` to fill a frame gap and scored 4 and 90: the frame size then
matched, but the gap sat in the wrong place and a few registers and spill offsets were off.

The cause is the one in `unused-spill-slot-from-folded-loop-entry-compare`, reached from another spelling. libultra's
tile macros take the right edge and compute the width as `((lrs) - (uls) + 1)`. When the original passed
`uls = img->s` and `lrs = img->s + img->w - 1`, combine folds the width to `img->w` but leaves a
`(use (reg))` of the pseudo that loaded `img->s` for that expression. Global allocation gives that pseudo no register,
and reload's `alter_reg` gives it a stack slot that no instruction reads or writes. So each folded width adds an
unreferenced slot to the frame, where the original's macros put it, and its RTL also changes live lengths and
allocation priorities nearby.

The source change, and the measured result before and after (scores, the judge used):

With `fast_judge.py`, then `compiler_experiments` (EXACT) and `suggest` (MATCH):
- The smaller function: remove `unused[2]` and write two widths, a CI8 `SHIFTL(((w + 7) >> 3), 9, 9)` line size and a
  `0x780 / ((w + 16) & ~15)` row count, as `((img->s + img->w - 1) - img->s + 1)`. 4 -> 0.
- The larger one: the same at four sites (the CI8 row count, the two CI4 `settile` line sizes
  `(((width >> 1) + 7) >> 3)`, and the CI4 row count `0x7A0 / (((width >> 1) + 16) & ~15)`). The CI4 row count also
  needed the width cast to `u16` before `>> 1` to keep the target's `srl`. Two flag locals tied on allocation priority
  also had to be declared and assigned in the target's order (`flips` before `flipt`): global.c breaks a tie by allocno
  number. 90 -> 0.

How to recognise it: the target's frame has 4-byte or 8-byte slots that nothing loads or stores, in a function that
builds tile or texture-rectangle commands from a struct's `s`/`t` edge and a width or height. Count the folded widths:
each one gives one slot. Writing the width in the macro's edge form is the original's own source, not scaffolding,
whereas an unused array is.

Failed experiments that would otherwise be repeated:

- `s32 unused[2]`: the frame size is right, but the slot lands before
  the address-taken locals and spill slots instead of among the reload slots (4 and 90 at best).

What is controlled evidence and what is one function:

Verified on two functions of one game, both now matched and recorded by the app. The mechanism (a combine USE pseudo
spilled to a slot nobody touches) is the same as in the earlier finding about a folded loop-entry compare under KMC
GCC 2.7.2. Which widths took the edge form was found by trying the sites, not predicted.
