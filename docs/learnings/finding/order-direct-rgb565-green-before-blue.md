---
title: Ordering a direct RGB565 green decode before shifted blue
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A native triangle renderer decoded the red, blue and green channels from
the same sampled RGB565 word. Blue used an unsigned shift followed by the
mask 0xf8. Green used a mask followed by a right shift.

Writing green before blue while keeping both expressions unchanged improved
the isolated linked score from 40,177 to 40,032. SN64 GCC 2.7.2 as0001 used
`-G0 -mips3 -O2 -mgas -meb -mhard-float` in both attempts. The green mask
wrote v1 from a0 as in the target. The blue stack store remained absent
and the frame stayed at 0x1d8 bytes.

Changing blue to mask before the shift slightly regressed this candidate's
baseline. The ordering result is an observation from one renderer. The
repair tests cover distinct, private scalar destinations and the same
packed input.
