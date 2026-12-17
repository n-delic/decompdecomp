---
title: Reusing later overlay texture storage in the base draw
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Two projected draw arms had a base texture S coordinate from byte zero
and an overlay texture T coordinate from byte three. The overlay
assigned its T local after the base draw had finished reading S. Reusing
that local for the earlier bounded S value produced the target register
at both base S stores.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked score
improved from 36,706 to 36,686 in one N64 draw function. The frame stayed
at 0x1a8.
