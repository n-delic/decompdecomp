---
title: agbcc countdown fill indexed by counter
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a GBA leaf clearing a 14x3 table of records
(`struct { u8 b[3]; u32 x; }`), a `strb` walking a pointer down (`subs r0, #1`) with its counter in another register,
old_agbcc -mthumb-interwork -O2.

The source change, and the measured result before and after (scores, the judge used): typed records with the inner clear
written `for (k = 2; k >= 0; k--) b[k] = 0;` scored 60 (one `movs` out of place); written counting up,
`for (k = 0; k < 3; k++)` (or `k <= 2`), it is exact, 0, in the app's judge. The compiler reverses the counting-up loop
and sets the new counter start after the other loop set-up. decomp-repair rule `countdown_array_fill_count_up`
(RetroReversing/decomp-repair#4927) does it.

Failed experiments that would otherwise be repeated: none; the m2c draft's goto countdown (740) was rewritten by hand.

What is controlled evidence and what is one function: one function.
