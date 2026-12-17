---
title: Applying the native RGB565 green mask before shifting
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native draw extracted the six RGB565 green bits by shifting right three
places and masking with 0xFC. Masking the input with 0x7E0 first and then
shifting right three places gives the same result and changes instruction
scheduling and register allocation.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked score
improved from 36,476 to 36,201 in one N64 draw function. The stack frame
stayed at 0x1a8. The same edit had raised the score on an earlier
candidate whose neighboring blue decode used a different expression.
