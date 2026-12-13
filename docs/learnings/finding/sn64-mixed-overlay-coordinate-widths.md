---
title: Mixed carrier widths change scheduling across overlay arms
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

Three switch arms in an N64 renderer each held a texture coordinate in an arm-local signed word. Each path assigned a byte multiplied by 16 and consumed it through a signed halfword store.

Narrowing the coordinate to a signed halfword in two arms reduced the app score from 64,801 to 64,641. Narrowing only the second of those arms scored 64,651. Narrowing all three scored 64,791. The selected edit emitted the same 11,789 instructions and retained the baseline 0x1a8-byte frame.
