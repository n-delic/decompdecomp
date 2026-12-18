---
title: Consecutive overlay T texture carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

An N64 renderer decodes the second and third overlay vertices’ T coordinates
from bytes 3 and 5 of the texture staging buffer. Both values are multiplied
by 16. One carrier is a signed word and the other is an unsigned halfword.
Either holds the values exactly, in the range 0–4080. The output uses one
implicit conversion to a signed halfword and one explicit cast.

Exchanging the two complete assignments and reads in the overlay lowered the
linked score from 28,125 to 28,115. The third coordinate’s scale and store
gained the target register. The second coordinate’s two affected operands
still differ from the target. The candidate still emits 11,843 instructions
and uses the same 0x198-byte stack frame. The measured profile was
`-G0 -mips3 -O2 -mgas -meb -mhard-float`.

The `exchange_overlay_later_t_carriers` repair finds the two function-scope
declarations, then checks the overlay lifetimes and consecutive stores. A
separate switch arm has a leading local declaration that shadows one
carrier. The repair leaves that arm’s local intact. Tests also reject a
shadow in the edited arm, an extra coordinate read, or a volatile carrier.
This is a linked observation on one function.
