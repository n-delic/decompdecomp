---
title: SN GCC emits matching reflection branches in two angle planes
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 movement routine reflects an angle into the first half of its range
for each of two plane calculations. Each reflection masks the input to
eleven bits, preserves the midpoint at 1024 and otherwise selects the
positive or negated value masked to ten bits. The second calculation
subtracts 1024 from a new unsigned halfword read after the intervening
calls and stores.

The linked score went from 225 to 0 with the same compiler profile.
The exact source uses the same GNU statement-expression shape for both
reflections. A scoped scratch carries the masked phase through the
midpoint guard and the positive or negative path into the existing
destination. The first reflection captures its unsigned halfword once.
The second retains its later read and bias, and the following sign test
retains its own read. The signed comparisons and negation remain within
range for every possible halfword. Exhaustively checking both input
planes gives the same folded angle as the original arithmetic.

An isolated linked replay varied only the two reflection expressions.
Changing the first alone scored 235, and changing the second alone scored
265. Changing both scored 0. The two lexical shapes affect allocation
together in this function. Existing statement-expression repairs address
different source shapes, so this result remains manual evidence.
