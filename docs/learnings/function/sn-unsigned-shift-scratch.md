---
title: SN GCC scratch reuse around an unsigned shift
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 routine loads an unsigned halfword and shifts it left by 16. It copies the
shifted word and uses an arithmetic right shift by 15 to form a lookup offset.
The target writes the first shift and offset into the same register and reuses that
register for the next halfword's shift and sign check.

Removing old scopes around the copy and a later shift, and staging the left shifts
as unsigned with a signed cast of the result, brought the linked score from 55 to
15. On this compiler, the cast preserves the high-bit pattern used by the arithmetic
right shift without relying on signed left-shift overflow.

The exact version reused the existing signed scratch variable for the first shifted
word, including its two reads before the following sign check overwrites it. Two
nested `do { ... } while (0);` scopes enclose only that first assignment. The sibling
zero reset is written directly. The final linked score was 0 and the app verified
the match under the same profile.

The scratch-reuse variants with zero or one nested scope scored 50. A scope around
a nearby use and a scope around the producer can affect register allocation
differently. The reset and nesting depth here remain observations from one function.
The existing fence-edge and statement-scope repairs cover smaller edits, while
the measured result depended on the combined changes above.
