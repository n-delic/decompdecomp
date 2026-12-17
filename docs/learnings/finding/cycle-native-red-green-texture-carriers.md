---
title: Rotating native red, green, and texture halfwords
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native draw arm decodes two RGB565 channels and scales a masked
texture byte. Each result is nonnegative and fits a signed or unsigned
halfword. Reassigning the three carriers together restored the target
red and green stores at offsets 0xae and 0xbe, as well as two
corresponding loads for the packed red and green store.

With -G0 -mips3 -O2 -mgas -meb -mhard-float the linked score fell from
38,426 to 38,200. An exchange of the two color carriers alone scored
38,800. The three-way rotation retained the 0x1a8 frame and 11,834
emitted instructions. These are results from one function.
