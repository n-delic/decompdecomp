---
title: use a word comparison for a bounded countdown
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A renderer loaded a signed halfword face count, entered its loop only
for positive counts, and decremented the count once at each back edge.
The count entered the loop in the range 1 to 32,767. The decrement
therefore produced a value in the range 0 to 32,766, where the word and
signed halfword comparisons agree.

Removing the cast from the back-edge comparison let the compiler
branch directly on the word decrement, using the target's register.
It removed one instruction and lowered the linked ROM score from
55,467 to 55,362. The stack frame stayed at 0x1c8.

The same score resulted when a scoped signed local held the loaded
value for the entry guard and the existing word counter received a copy.
Changing only the entry guard tied at 55,467. Width choices for
neighboring loops have produced different results under the same flags.

Synthetic tests cover the comparison and separate entry guard forms and
reject a loop that modifies the count before its decrement.
