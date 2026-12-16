---
title: Reusing an overlay coordinate for a projected red channel
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected quad emits a base draw before it decodes texture coordinates for an optional overlay. The first red channel used a block-local unsigned halfword. The overlay initialized a signed halfword for a texture coordinate after the last base red read.

Reusing the overlay halfword in the base draw lowered the full-function link-and-compare score from 49,152 to 49,136 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The first red store moved from stack offset `0x16E` to the target's `0x96`. The frame shrank from `0x1E0` to `0x1D8` and both candidates emitted 11,819 instructions. The aligned instruction count increased from 9,925 to 9,926 with branch destinations normalized. The comparison still differs from the target.

The red decode starts in the interval 0–248. Its product with a signed halfword, divided by 4096, fits in the signed halfword that carries the coordinate. The rewrite retains the unsigned conversion at the packed color shift. The overlay still initializes the coordinate before reading it. In the same renderer, introducing separate shared records for the projected channels increased the score.
