---
title: agbcc keeps an all-ones byte OR only through a u16 local
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
fix: A target's `ldrb; orr rB, rMASK; strb` with 0xFF hoisted into a register, where ours stores the mask directly: `u8 *d = p->data; u16 w = d[i]; w |= 0xFF; d[i] = w;` (decomp-repair rule `byte_or_all_ones_wide_temp`).
---

What the function (or case) looked like and the exact compiler and flags:
A 30-instruction GBA buffer fill, `old_agbcc -mthumb-interwork -O2`: `count = udivsi3(a + b - 1, b)` then a `u32` loop over
`i < p->count + n` ORing 0xFF into each byte of a member array.

The source change, and the measured result before and after (scores, the judge used):
`p->data[i] |= 0xFF;` 435 -> 0 as above (app judge). The division is a call to the game's `udivsi3` with both operands
(`arm_moved_param_argument` found the second argument).

Failed experiments that would otherwise be repeated:
The same OR through `u8`/`u32` locals or a `u8`/`int` mask variable (130, the mask copied before the `orr`), a
`volatile u8 *` with a plain `|=` (105, the mask stored directly), an inline setter (130), `-fno-cse-*` flags (unchanged).

What is controlled evidence and what is one function: one function. Why only a u16 local keeps the OR is not traced in
the compiler source (hypothesis: combine does not see the loaded value's bits through the halfword subreg).
