---
title: Stage two neighboring texture bytes before reversing their scales
kind: function
compiler: N64 SN GCC 2.7.2 (sn-n64-272-0001)
evidence: observation
date: 2026-12-19
---

In a projected quad, two adjacent assignments read offsets 2 and 3 from
the same ordinary UV scratch pointer, multiply each byte by 16, and
write the results into distinct scalar locals. Read both bytes into
unsigned byte locals in offset order, then scale offset 3 before
offset 2. Each original destination keeps its original coordinate.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score fell
from 22,312 to 22,307. The load at offset 3 regained its target position
and operands, while two nearby scale instructions changed register
operands. The emitted instruction count stayed at 11,854. The prior
Rust registry generated 1,081 proposals without this source.
