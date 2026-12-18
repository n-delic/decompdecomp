---
title: Rotate the first two overlay vertices' UV carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

An N64 renderer loads the first two UV pairs from four texture bytes and
scales each by 16. Reassign the first S value to the old second T carrier,
the first T to the old first S carrier, and the second S to the old first T
carrier. Give the second T its own signed halfword local. The largest
coordinate is 4,080. Each store keeps the value of its original texture byte.
The later assignment that reuses the first S carrier for fourth T stays in
place.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score moved from
28,075 to 28,045. Three coordinate scales and their three stores use the
target registers. Four other rows stay mismatches. The 0x198-byte frame
and the 11,843 emitted instructions are unchanged. This measured trial used
an ordinary block-local second T and retained the original capture order.
