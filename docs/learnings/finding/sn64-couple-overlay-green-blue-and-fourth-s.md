---
title: Coupling shade and texture halfwords in a quad overlay
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

In a projected quad overlay, three simultaneously live values used different
halfword locals. Moving the second green shade into the fourth texture S
local, moving the third blue shade into the former green local, and moving
fourth S into an unused signed halfword restored the green spill and the blue
register. The color computations and texture load kept their order. The
third blue sample is bounded by the RGB565 mask, so its original signed and
new unsigned halfwords represent the same value.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked and
recorded score improved from 26,651 to 26,132. The frame remained 0x198.
Eleven target rows became exact and none lost an exact match. Moving only
green and fourth S scored 29,209 on the same source.

The rotate_overlay_green_blue_coordinate family in
exchange_overlay_red_coordinate checks the three initialization and use
sites, the independent unused destination, and the intervening vertex
cursor advances. It rejects additional uses, address escapes, macro uses
that can conceal an escape, and branches that enter the affected live ranges.
