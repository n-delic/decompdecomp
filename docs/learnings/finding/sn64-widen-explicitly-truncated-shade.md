---
title: Widening an explicitly truncated shade carrier changes SN GCC scheduling
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

An N64 renderer kept the first vertex’s red shade in an unsigned halfword. Every assignment either explicitly converted its value to an unsigned halfword or assigned a constant in range. The consumers used a signed halfword cast for arithmetic or shifted the value left by 16 for color packing.

Changing the carrier to a signed word preserved the values. The app saved 64,432 from 64,641. On the exact-frame comparison candidate the isolated judge scored 64,710 from 64,919. Both builds with the widened carrier emitted 11,785 instructions, four fewer than their respective baselines. Their original frame sizes were retained at 0x1a8 and 0x190 bytes respectively.
