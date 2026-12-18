---
title: Exchange the fourth overlay S with a green carrier
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected overlay in an N64 renderer holds the third green component
in a function-wide unsigned halfword and the fourth S texture coordinate
in a block-local unsigned halfword. The green component is at most 252,
and the texture byte scaled by 16 is at most 4,080. Exchanging the two
carriers keeps both decoded values and their original stores. The fourth
coordinate's signed-halfword cast and normalization call stay in place.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score moved
from 27,907 to 27,897. The fourth S scale and store both gained the target
register. Two green instructions still differ in their register. The
0x198-byte frame and 11,843 emitted instructions were unchanged.
