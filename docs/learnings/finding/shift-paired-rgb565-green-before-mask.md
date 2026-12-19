---
title: Shift paired RGB565 green components before masking
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-19
---

Two native triangle paths decoded the green channel of an unsigned
RGB565 halfword with a mask of 0x7E0 followed by a right shift of three.
Shifting before applying the corresponding 0xFC mask gives the same
green result for all 65,536 input words. Writing this form in both
paths reduced the linked score from 23,893 to 23,855.

In these paths, the compiler emitted a different green-channel
instruction order and aligned four nearby red-channel instructions.
Two previously exact rows changed, so the exact count rose by two.
The frame and instruction count held, and a fresh link reproduced the
complete comparison. Changing either path by itself scored 24,014.

The repair checks the same input word feeds red, green and blue in each
source block. When two blocks write the same three channel locals, it
offers the paired change along with the individual variants.
