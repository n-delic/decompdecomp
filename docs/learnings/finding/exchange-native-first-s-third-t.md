---
title: Exchange the first S and third T halfword captures in a native quad
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

The first S and third T came from independent eight-bit fields of
two packed texture words. The first S used a private single-field
record and the third T used a scalar halfword. Exchanging the two
captures and their sole output uses preserved all coordinates and
writes in source order.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 28,738 before and 28,718 after.
The same exchange on a separately measured source with the target's
0x190 stack frame improved 30,693 to 30,673 and extended the exact
opening from 309 to 313 instructions. A separate exchange of the
fourth T with the second blue channel produced a much worse score.
