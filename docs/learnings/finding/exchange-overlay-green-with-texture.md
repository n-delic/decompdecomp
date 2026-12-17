---
title: Exchanging overlay green and texture halfword carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay carried an RGB565 green component and a scaled texture
coordinate in two halfword locals. Exchanging those carriers restored the
target register and stack use around the overlay's packed color and texture
writes. The overlay initialized both values before reading them, and their
casts preserved the original promotions at each use.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked score
fell from 37,222 to 37,125 in one N64 draw function. The stack frame stayed
at 0x1a8.
