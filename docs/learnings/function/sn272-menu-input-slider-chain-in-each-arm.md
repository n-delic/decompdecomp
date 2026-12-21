---
title: A value picked by if/else and tested by one shared chain was the chain written in each arm (SN GCC 2.7.2)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 controller-poll and menu-input routine (func_800C70E8, 426 instructions, decompdecomp-forsaken), 0006 build at
`-O2`. For a slider item it picks the button word by a flag (`v = held[i]` or `v = pressed[i]`) and then steps the
slider on `v & 0x200` / `v & 0x100`, clamping and playing a sound. The target has the step chain twice, one after
each arm: the `-=` sub-arm exists once (the second copy's `bnez` jumps into the first's: cross-jumping merged the
identical blocks), while the two `+=` sub-arms stay apart with different branch layouts (`bc1tl` in one, `bc1f; j`
in the other).

The source change, and the measured result before and after (scores, the judge used):

- A plain rewrite from the target (struct copies of the pad and status records, `pressed = cur & ~prev`, the menu's
  item records) instead of the saved best (8695): 5565 under the function's saved 0004 profile, 2865 under 0006.
- The shared chain after the `if`/`else` written in full at the end of both arms: 2865 -> 645 (0006). Under GCC 2.7.2
  cross-jumping only merges blocks that end identically, so the duplicated source shows as one merged and one
  separate copy; a single shared chain gives one block both arms reach.
- The select arm's three stores in the order `gActiveDataPtr = item.data; gSceneStateFlags |= 0xA; gMenuCachedValue =
  menu->m16;` (m2c had the flags first): 645 -> 0. Of the six orders, two gave 0.
- Applied as a per-function profile through an exact `compiler_experiments` trial; the same C scores 3490 under 0004.

Failed experiments that would otherwise be repeated:

None needed beyond the store order: the rewrite followed the target block by block.

What is controlled evidence and what is one function:

One function. The cross-jump reading (one shared copy, one separate) is a general GCC 2.7.2 behaviour; the library's
`block_tail_into_if_arms` does this move for plain statements only (repair request 1797891312-213c asks for a
compound `if`/`else if` tail).
