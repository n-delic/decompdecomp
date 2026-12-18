---
title: reuse named refill count for reserve
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-18
---

A native N64 packet refill already took its bucket count from a signed
local initialized to 16. The target used the same register for the
constant and the updated reserve address.

Changing the count local to unsigned word storage allowed the C to carry
the updated reserve address after its count store. The compiler moved the
existing packet load and its branch test into the target register. The
linked score fell from 24,128 to 24,118 with the same 0x190 frame and
11,850 emitted instructions. A fresh link reproduced every comparison
row. The repair checks that the count has no later use and the target
refill stores the count and reserve address from the same register.
