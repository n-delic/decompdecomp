---
title: Byte-sized comma-guard predicate changes global allocation
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001)
evidence: observation
date: 2026-12-11
---

An N64 renderer tested a full batch first, then used a comma expression to
compute a partial-batch predicate and update a loop-carried value. The predicate
local held the bitwise AND of two comparisons and was read once as the last
comma operand. SN64 GCC 2.7.2 used
`-G0 -mips3 -O1 -mgas -meb -mhard-float`.

With the shifted counter assigned separately on the call and skip paths, a
one-line change from `s32` to `u8` for the predicate moved the isolated linked
score from 412 to 0. The live judge then recorded a byte-identical match across
286 instructions, improving its saved score of 25. The prior live source kept
one counter temporary live across the callback condition. Narrowing just its
predicate gave 437. Separately wrapping the real scale-word store in a
one-iteration scope on the split-counter source gave 30, with two saved
registers exchanged.

Allocation dumps from the two split-counter builds report four references
each for the three competing command constants. Their live lengths in case-one,
case-zero, and scale order changed from 476, 478, and 480 to 480, 482, and 484.
The GCC 2.7.2 allocno comparator predicts that the latter two tie at the
truncated priority of 165 after the change. The scale constant has the lower
allocno of those two and gets the last available saved register. The case-one
constant keeps its register and the case-zero constant is materialized at the
store. This explains the two builds using the observed lifetimes and the
available GCC source. The result comes from one function under this profile.
