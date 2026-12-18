---
title: Rotate overlay RG carriers and group blue with green
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

In an N64 renderer, the second vertex's blue decode followed the third
vertex's red and green decodes. Move it beside the second green decode
from the same sampled color. Rotate the carriers for the second green,
third red, and fourth green values, including each value's use in its
original RG store. All three values fit the existing unsigned halfwords.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score moved
from 28,045 to 27,922. The second blue mask and shift return to the
target order, and the fourth green spill takes the target stack slot.
The 0x198-byte frame and 11,843 emitted instructions are unchanged.
The total exact aligned rows fell from 10,302 to 10,264 as other
register assignments changed. The weighted score improved as more
expensive differences fell. Grouping the blue decode alone raised the
score to 28,229.
