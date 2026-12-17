---
title: Giving the second overlay texture coordinate its own halfword local
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected quad reused a signed halfword local in the base and overlay
draws. Moving the overlay byte-2 capture and its single normalized store
to an unused signed halfword local matched the target load of byte 2.
The scaled byte fits either local, and the capture and store remain at
the same points in C.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score improved from 34,624 to 34,598 in the same 0x198 frame.

The `split_overlay_second_s_into_unused_halfword` repair checks the
capture-to-store live range and uses only a declared signed halfword
local with no other references.
