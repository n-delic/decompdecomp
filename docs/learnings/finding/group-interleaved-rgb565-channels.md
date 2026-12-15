---
title: group interleaved rgb565 channels
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

An overlay draw unpacked its second and third RGB565 words in one
straight-line run. It extracted the third word's green and red
channels between the second word's green and blue channels.

Moving the second word's blue capture before both third-word captures,
then extracting the third word's red before its green, lowered the
linked ROM judge score from 55,908 to 55,893. Both packed input words
are already local unsigned halfwords. Each extraction writes a
different local halfword, and no extraction uses the others' results.
The change leaves the input reads and all output stores in place.

Changing the corresponding order in either of two other projected
draw paths failed to improve the same baseline. Changing the texture
load order or staging extra blue halfwords in those paths also scored
worse. The targeted replay of existing RGB565 repairs did not generate
the three-statement order.

The score change is an observation from one N64 function with the flags
above. The synthetic test checks the exact statement order and rejects a
dependency, an intervening branch, and a volatile destination.
