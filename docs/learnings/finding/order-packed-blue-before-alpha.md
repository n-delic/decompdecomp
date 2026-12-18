---
title: Place packed overlay blue before alpha in the sum
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected overlay in an N64 renderer packs a decoded blue component
with an alpha byte in a vertex's BA halfword. The blue component is at
most 248 before the packing shifts, and alpha is an unsigned byte.
Putting the shifted blue expression first in the addition keeps the
packed value and changes the selected accumulator.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score moved
from 27,897 to 27,872. The alpha load, two blue shifts, add and halfword
store all gained the target registers. Every other linked row, the
0x198-byte frame, and the 11,843 emitted instructions were unchanged.
