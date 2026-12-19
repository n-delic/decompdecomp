---
title: Separate native quad texture coordinates from blue shade storage
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

Two native quad arms reused color locals for scaled texture coordinates.
The local holding the second vertex's S coordinate in one arm held a red
shade in the other. A different shade local held the second vertex's T
coordinate in the latter arm.

Give the two coordinates separate signed halfword locals. In the first
arm, reuse the former S coordinate's local for the third vertex's blue
shade, from the RGB565 extraction through the packed output store. Keep
the original read and store order. The decoded blue value is at most
248 and the scaled T coordinate is at most 4,080. Both fit the new
bindings and preserve the values used by the original stores.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, separating both texture
coordinates scored 23,284 from a baseline of 23,274. Including the blue
binding lowered the whole linked score to 23,114. The frame stayed at
`0x190` and the candidate emitted 11,855 instructions. The aligned exact
count rose from 10,493 to 10,525. The change put the fog alpha into
`$s7` at an early sample, clamp and packed store.

The linked measurements come from one function. The repair fixture
checks the complete rewrite and rejects additional or address-taking
uses, a wider low-byte extraction, shadowing, and an incompatible type.
