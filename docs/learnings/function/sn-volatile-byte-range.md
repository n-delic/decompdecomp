---
title: SN GCC byte range cast preserves two loads
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 function checked whether a volatile unsigned byte was one or two.
It performed a second, ordinary read only if the range test failed. The target
uses `lbu`, subtracts one, compares with `sltiu`, and branches before the second
`lbu` from the same location. The target has no byte mask in the range test.

The saved score was 300. An archived source using the SN GCC function override
scored 100. Changing the cast of the subtraction result from `u32` to `u8`
under that profile gave a linked score of 0. An isolated replay changed only
that cast and reproduced 100 to 0. The app also verified the exact match.

For byte values one through 255, subtracting one yields the same value under
either cast. For zero, both casts wrap to values greater than two. The test
preserves the same result for all 256 byte values, and the edit leaves both
read expressions and the short-circuit operator in place. The code-generation
result was observed on one linked function.
