---
title: Sharing a projected texture halfword with a native blue channel
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Two mutually exclusive draw cases used separate halfwords for a
projected color or texture value and a native RGB565 blue channel.
Moving the projected declaration to function scope let the native
case store its blue value there. The native decoder bounds the scaled
blue value to 0 through 248, which fits in the signed halfword passed
to the existing color publication helper.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score improved
from 39,163 to 39,107. The alpha load, right shift, and addition in the
native blue-and-alpha pack matched their target instructions. The blue
spill still used a different stack offset. The frame stayed at 0x1d8,
and the candidate emitted 11,830 instructions after the change.
