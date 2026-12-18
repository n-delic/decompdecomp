---
title: Pair a bounded overlay red carrier with texture store order
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

In a projected quad overlay with a scoped fourth texture coordinate and an
already staged third screen pointer, the second vertex used a signed
halfword for its masked red component. A previously consumed unsigned
halfword could hold the same bounded value.

Reusing that unsigned carrier and writing the second S before T together
moved the linked score from 28,446 to 28,442 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. Both builds
emitted 11,843 instructions. The two texture stores regained their original
order and their individual output offsets. The red spill moved from the
target offset `0xae` to `0x14e`, so the gain came from the store order.

The same red transfer with the earlier T-before-S order scored 28,452.
The selected existing repairs produced 117 children from the 28,446
parent. The coupled repair keeps the already staged screen pointer and
the scoped texture coordinate. This evidence covers a single overlay.
