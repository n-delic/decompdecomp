---
title: Packing a captured overlay blue halfword at its store
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay captured the packed blue component beside the red and
green decodes. Keeping blue as a signed halfword in the range 0–248 and
expanding it in the blue and alpha store's block preserved the same
packed value. The compiler scheduled the color and texture writes closer
to the target.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, this reduced the independently
linked score from 37,327 to 37,222 in one N64 draw function. The stack frame
stayed at 0x1a8.
