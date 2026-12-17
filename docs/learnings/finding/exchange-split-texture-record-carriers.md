---
title: Exchanging scalar and record carriers for a split texture word
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native texture path assigned the scaled high and low parts of the
same word to an unsigned halfword scalar and an unsigned halfword
record member. Exchanging the two carriers at their assignments and
their adjacent texture stores restored the target register on the low
part's shift.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the linked score fell from
38,436 to 38,426. The frame stayed at 0x1a8. A four-carrier rotation
restored three other early register operands and scored 38,686.
These are observations from one function.
