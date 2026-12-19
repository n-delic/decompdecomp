---
title: Exchange native red and blue with a multiplied blue channel
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

A native triangle decoded red and blue from the same RGB565 word.
The blue producer multiplied its masked five bits by eight. The
existing exchange recognized only the equivalent left shift.

Exchange the two halfword bindings at their producers and their two
packed output reads. The masks bound both values to 248. Keep the
green binding, extraction spelling, and store order in place.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score fell from
23,104 to 23,094. Two red instructions now use the target's `$s6`.
Two blue operands changed and still differ. The frame remained
`0x190` and the candidate emitted 11,855 instructions.

The preceding assembly-guided proposal set offered the shifted family
without generating this source. The fixture covers both spellings and
rejects a wider mask, a different packed input, and a different multiplier.
The linked measurements come from one function.
