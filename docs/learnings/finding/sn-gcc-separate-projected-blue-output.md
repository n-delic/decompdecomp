---
title: Separate raw and drawn blue in a projected RGB565 quad
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-14
---

One projected quad arm in an N64 renderer split its RGB565 blue
component into a raw halfword and a draw halfword. The draw halfword
starts with the unscaled value. The optional light scale and saturation
update only the draw halfword, which is then shifted and packed with
alpha. The overlay still decodes a fresh blue value into the original
local before packing it.

This reduced the recorded linked-byte score from 59394 to 59289.
The raw input to the signed multiply and the overlay initialization
stayed in place. The existing `split_projected_green_draw_channel`
repair now accepts the blue decode and blue/alpha pack as well.
