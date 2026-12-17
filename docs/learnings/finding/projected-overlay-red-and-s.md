---
title: Exchanging red and texture S halfwords in a projected overlay
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The second overlay vertex kept its red shade and S coordinate in
separate halfwords. Exchanging both destinations and their original
uses kept the decoded RGB565 value and scaled texture byte unchanged.
Both values fit either signed or unsigned halfwords.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score changed
from 35,739 to 35,735 in a 0x198 stack frame. The halfword write to the
projected texture buffer and the red component's shift matched the
target exactly. Nearby green instructions still differed in their
ordering and stack offsets.

The released `exchange_overlay_red_coordinate` repair already emits
this source change.
