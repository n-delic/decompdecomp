---
title: SN GCC shares the times-five term across two record addresses
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 routine reads a byte ID from one volatile base reload and
forms two record addresses. One has a stride of 1296 and the other
a stride of five. The target computes five times the ID once, uses
it to build 81 times the ID and shifts that left by four for the
larger stride. Both biased offsets precede the base operand in the
machine adds.

The linked source moved from 90 to 10 by staging a string-copy
argument and spelling an earlier times-fifteen expression with
an explicit shift and subtraction. Staging the smaller record
address as an O32 integer sum reached 5. The final source staged
the 1296-byte stride as explicit signed local assignments, then
added its biased offset to the same integer base. The app verified
a linked score of 0 under the same profile.

Plain block locals without a statement expression also scored 0.
Unsigned arithmetic for the staged stride also scored 0. Using
ordinary pointer arithmetic for the final base addition scored 5.
The intermediates fit in a signed word for all byte values. The
Rust repair offers the plain staged form when the target shows the
same global byte load, shared times-five term and both address sums.
Its generated C exactly matched the independently linked control.
