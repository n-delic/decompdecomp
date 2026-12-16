---
title: Sharing an overlay blue binding across switch arms
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

Two projected overlay arms each decode an unscaled blue component and load a later texture coordinate. Both assignments precede their respective reads. A third arm uses the blue component without referencing that coordinate.

Exchanging the bindings in the first two arms and using the coordinate binding for blue in the third lowered the linked score from 43,875 to 43,865. With branch destinations normalized, five additional instructions aligned. The blue component's stack offset changed from `0x1AE` to the target's `0xA6` for three stores and two reloads. Both builds used a `0x1D8` frame and emitted 11,827 instructions.

The measurement used SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The largest blue component is 248 and the largest coordinate is 4,080, so both fit in either halfword. The rewrite verifies that each value is initialized before use and confined to its arm.
