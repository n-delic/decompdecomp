---
title: Reusing a finished blue halfword in a projected overlay
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected renderer decoded the same RGB565 blue component in its base
draw and in a subsequent overlay. The base draw had finished using its
signed halfword, and the overlay assigned its own decoded value before
packing it. Reusing the base halfword preserved the color arithmetic and
changed the order of the shifts near the output store.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked score
fell from 37,040 to 36,950 on one N64 draw function. The frame stayed at
0x1a8.
