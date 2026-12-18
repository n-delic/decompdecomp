---
title: Place packed blue before a private alpha byte field
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A base quad in an N64 renderer combines a narrowed blue halfword with
an alpha byte from a one-field local struct. Keeping the narrowing cast
and writing the shifted blue expression first in the sum changes the
selected accumulator. The packed value and store address stay the same.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score moved
from 27,567 to 27,547. The alpha load, blue right shift, sum, and halfword
store gained the target registers. The blue left shift gained the target
destination register and still used a different source register. The
0x198-byte frame and 11,843 emitted instructions were unchanged.
