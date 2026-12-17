---
title: Replaying the local refill count at a second packet site
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The existing `localize_packet_refill_count` repair reproduced the
previously verified refill rewrite and found another site where
declaring the constant before the count check improved allocation.
The second site used the same shape with a different input bucket.

With sn-n64-272-0001 and flags
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking measured
30,164 before the second rewrite and 30,040 afterward. The frame stayed
at 0x198. On a separate 0x1A0-frame candidate, the first rewrite moved
30,856 to 30,813. Replaying the same repair at other sites in the
0x190-frame candidate left its 476-instruction opening unchanged.
