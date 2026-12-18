---
title: Staging masked RGB565 blue before the next color load
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

In a native triangle draw path, the source extracted green and red from
one RGB565 word, loaded a second word, extracted its red and green, then
returned to calculate blue from the first word. Moving the masked blue
calculation before the second load changed the emitted schedule. The
second word's load and both of its decodes kept their source order.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
and recorded score improved from 27,486 to 27,482. Both candidates used
a 0x198 stack frame and emitted 11,843 instructions. Five target rows
became exact and one previously exact row changed in the triangle
decode window. Moving the first green ahead of blue or the second red
ahead of green separately raised the score.

The `gather_rgb565_blue` repair stages the masked blue calculation when
the two words and all channel outputs are distinct locals, the load
address does not use the blue destination, and none of those locals
escapes by address.
