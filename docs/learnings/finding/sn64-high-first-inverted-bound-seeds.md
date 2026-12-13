---
title: SN GCC 2.7.2 emits both seed moves when the high depth bound is assigned first
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A native triangle path seeded its low and high depth bounds from two signed halfwords. It compared the seeded bounds and swapped them as needed, then incorporated a third depth before normalizing the range.

Giving the high bound the first input, giving the low bound the second input, and testing the first input against the second preserves the same minimum and maximum. Writing the high seed first emitted two moves where the preceding source emitted one. The target also had two moves at that point, though its registers still differed.

The app judge saved 66,416, down from 66,511. The linked preview scored 66,236 and 66,331 respectively. The frame stayed at 0x190 bytes and the candidate gained one instruction. In another path, the low-first order from the earlier finding still produced the measured gain. [Inverting seeded integer bounds](sn64-invert-seeded-integer-bounds.md)
