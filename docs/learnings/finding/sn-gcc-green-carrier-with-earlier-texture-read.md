---
title: exchange green shade with a texture coordinate read by an earlier vertex
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A renderer decoded RGB565 green and the high byte of a texture word into
signed halfword locals. Green was at most 252. The unsigned texture
word gave a high byte of at most 255, scaled by 16 to at most 4,080.
The texture coordinate fed the earlier vertex store and green fed the
packed red/green store of the following vertex.

Exchanging the two initializers and their sole reads lowered the linked
score from 53,467 to 53,462. The stack frame stayed at 0x1C8. The repair
requires an unsigned halfword texture input and preserves the order of
the two vertex stores. The measured score is an observation on one
renderer.
