---
title: Exchanging an overlay red channel with a texture coordinate
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected overlay decodes a red channel into a signed word and a texture coordinate into a signed halfword. Both values remain live until the overlay writes the packed color and the next vertex's coordinate.

Exchanging the two bindings in this overlay lowered the linked comparison score from 45,973 to 45,423 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The red reload moved from `0x1A6` to the target's `0x96` stack offset. Both candidates used a `0x1D8` frame and emitted 11,827 instructions. With branch destinations normalized, 9,942 instructions aligned, up from 9,938.

The RGB565 red decode is bounded by 248 and the texture coordinate is a byte times 16. A signed halfword holds either value. The rewrite keeps both bindings' assignments before their reads and proves that neither overlay value is read on exit from its switch arm.
