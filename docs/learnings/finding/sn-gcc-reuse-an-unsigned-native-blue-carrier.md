---
title: reuse an unsigned native blue halfword in another switch arm
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native renderer used a scoped unsigned halfword to hold the third
vertex's blue channel. It decoded the channel as the low five bits of a
color word multiplied by eight. The resulting range of 0 to 248 fits the
signed halfword already assigned to blue in other switch arms.

Using the existing halfword for the assignment and its sole read kept the
packed color store's high byte unchanged. The linked judge score fell
from 52,713 to 52,488, and the frame stayed at 0x1C8.

The repair requires the bounded decode and the packed store. It rejects
address escapes, wider masks, and scalings that might exceed the signed
halfword. The score change was observed on one renderer.
