---
title: RGB565 signed halfword capture order
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-18
---

An N64 renderer extracts the green, red, and blue components of a packed RGB565 word in a native draw arm. The green result goes into an ordinary signed halfword and the red result goes into an ordinary unsigned halfword. The linked comparison used `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

Moving the red extraction before the green extraction made both mask instructions exact and made both shift counts match. The two shift destination registers still differ. The decompdecomp score fell from 25,631 to 25,601. The exact instruction count rose from 10,348 to 10,350 with the same 0x198-byte frame. An independent link reproduced every instruction row.

Moving an adjacent packed-texture read instead raised the score to 26,381. Combining that read move with the red-first extraction scored 26,351. The two assignments have separate destinations, read the same unsigned halfword and produce values that fit in both signed and unsigned halfwords.

The compiler result comes from one function. The Rust regression covers the signed halfword destination and blocks volatile or address-taken destinations, signed packed inputs and aliased volatile types. The existing `decode_rgb565_red_before_green` family can emit this source change.
