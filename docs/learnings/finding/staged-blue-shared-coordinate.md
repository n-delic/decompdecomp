---
title: Staging projected blue in a switch-wide coordinate
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

One projected quad uses a signed texture-coordinate halfword shared by several switch arms. In its base draw, the halfword is free before the texture decode. The overlay and other arms initialize it before reading it.

Staging the second blue channel in that shared halfword lowered the linked comparison score from 47,058 to 46,237 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. Both candidates used a `0x1D8` frame. The candidate added a halfword store for the clamp and a reload at the output. They use `0xA6`, while the target's corresponding slot is `0x166`. The instruction count rose from 11,824 to 11,827, and 9,962 instructions aligned with branch destinations normalized, up from 9,922.

The base keeps the raw unsigned value through the scale calculation, then uses that halfword for the coordinate. The signed halfword holds the blue even when scaling is skipped. Checking the lifetimes in each switch arm preserves later uses of both bindings.
