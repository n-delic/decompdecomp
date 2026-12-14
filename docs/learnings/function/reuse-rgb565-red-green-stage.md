---
title: Reuse staged RGB565 red and green extraction temporaries
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

An N64 renderer with an 11,875-instruction target uses separate switch arms to unpack
RGB565 shades. Both arms extract the second red channel into an arbitrary unsigned
word before assigning it to the same unsigned halfword shade carrier.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`, reuse the first
extraction's unsigned word in the second arm. Each extraction assigns the word
before its only read. Remove the now unused declaration and keep the two distinct
shade assignments, their casts, and their placement in the arms.

The live judge improved from 64,069 to 64,059 with the same 11,784 candidate
instructions. The function remains open. This is one observation about the compiler's
output. The experiment does not isolate the responsible optimization pass.

Reusing the corresponding second red extraction across either of the first two
projected-quad pairs increased the score to 64,102 or 64,108. Reusing the first red
extraction in those pairs tied at 64,069. The useful change shared the second red
temporary across a projected quad and a projected triangle.

The `reuse_staged_rgb565_red_green` family checks ownership of every use of the
candidate temporary. It requires the same destination and disjoint switch arms.
The broader rewrite covers both red and green extraction shapes. The measured
improvement here used red.
