---
title: Writing overlay texture T through its halfword offset
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

An overlay vertex captured depth, wrote a normalized texture S, and then
published texture T. Expressing the T store as a signed halfword at byte
offset 10 preserved the field and value. The compiler scheduled the
texture and color writes closer to the target.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, this lowered the independently
linked score from 37,125 to 37,040 in one N64 draw function. The stack frame
stayed at 0x1a8.
