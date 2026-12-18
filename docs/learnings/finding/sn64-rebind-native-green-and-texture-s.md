---
title: Rebinding native quad green and texture S together
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A native quad path used one signed halfword for a decoded green channel and
another for a texture S coordinate written before the color store. Moving
green into a signed halfword that already held decoded green in a sibling
arm freed the former green local for S. The input reads, halfword operations,
and stores kept their source order.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked and
recorded score improved from 26,132 to 25,946. Both candidates retained the
0x198 frame. Six target rows became exact and one lost an exact match. The
target uses the released register for the texture-coordinate shift and
reuses a stack halfword for green.

The rebind_native_green_and_texture_s family in
reuse_rgb565_shade_across_switch_arms checks for a bounded unsigned
texture input, a masked green channel, and an initialization before each
use. It checks the texture and RG stores on the same output vertex and that
the sibling green local is idle in the selected arm.
