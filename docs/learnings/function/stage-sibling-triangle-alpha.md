---
title: Stage mirrored alpha defaults in the sibling packet branch
kind: function
compiler: N64 SN GCC 2.7.2 (sn-n64-272-0001)
evidence: observation
date: 2026-12-19
---

The scalar-first alpha sequence also works in a sibling triangle draw
branch that takes the palette bucket directly instead of adding one.
Initialize the second alpha scalar, then the first scalar and first byte
record. Copy the second scalar into its byte record and initialize the
last alpha before loading the bucket and resetting the previous page.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score fell from
22,302 to 22,297. Both candidates emitted 11,854 instructions. The only
changed comparison row now initializes the last alpha in `$s7` instead
of `$t1` in the packet refill branch's delay slot. The corresponding
change in this triangle path's other branch scored 22,307.

The previous `stage_mirrored_triangle_alpha` family required an explicit
comparison and a bucket expression with an added constant. The sibling
case uses an `else` block and reads the same ordinary global directly.
