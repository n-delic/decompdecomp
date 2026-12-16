---
title: Reusing the projected green binding before an overlay reload
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected quad emits both a base draw and an overlay. The base draw keeps a signed texture coordinate and an unsigned green channel live at the same time. The overlay reuses the coordinate variable and loads another texture byte before reading it.

Exchanging the base draw's halfwords lowered the full-function link-and-compare score from 48,348 to 48,001 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. One clamp store and the later reload gained the target's register and `0xBE` stack offset. The frame remained `0x1D8`, and the candidate emitted 11,822 instructions compared with 11,821 before. The weighted score improved while the number of aligned instructions with branch destinations normalized fell from 9,935 to 9,915.

The coordinate is a byte times 16. The green stays within a signed halfword after the scale calculation, and the packed color expression converts it back to unsigned. The rewrite proves that the base's coordinate value dies before the overlay and keeps the overlay's own reload and use intact.
