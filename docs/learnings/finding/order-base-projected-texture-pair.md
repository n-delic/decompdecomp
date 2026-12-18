---
title: Capture projected texture bytes three and four in ascending order
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

The base draw read eight consecutive texture bytes into distinct
coordinates. Capturing bytes three and four in ascending source
order let the scheduler issue the two loads in the target order.
The texture buffer and all eight coordinate values were the same.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
the full linked comparison improved from 28,718 to 28,698.
The two byte loads became exact and the candidate instruction
count stayed at 11,843. The released `schedule_scaled_uv_reads`
proposal reproduced the independently judged source byte for byte.
