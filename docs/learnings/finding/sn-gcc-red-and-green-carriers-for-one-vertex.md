---
title: exchange RGB565 red and green halfwords for one packed vertex
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A renderer decoded red and green from the same RGB565 word into a signed
and an unsigned halfword. Red was at most 248 and green at most 252.
Each stored value promotes identically in either halfword.

Exchanging the two initializers and the two reads in one native quad
arm reduced the linked score from 53,802 to 53,467. The decoded red still
fed the high-byte calculation and the decoded green the low operand of
the same packed store. The stack frame stayed at 0x1C8.

The repair requires both carriers to be private and initialized, both
decodes to come from the same word, and the final store to use the
result of that high-byte calculation. The linked score is an observation
on one renderer.
