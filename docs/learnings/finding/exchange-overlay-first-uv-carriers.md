---
title: Exchange the first overlay texture halfword carriers
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

One projected overlay decoded the first S and T coordinates from bytes
0 and 1 of the texture scratch buffer. Both values fit in signed halfwords.
The S used an overlay-local and the T used a function-local initialized in
this overlay before its single read.

Exchange the two bindings at the captures and at the corresponding stores.
This keeps the reads, destination fields and publication order of the two
coordinates. The linked judge improved from 56,676 to 56,671. Both candidates
emitted 11,806 instructions with a 0x1c8 frame. One additional aligned
instruction was exact. The exchanges involving the next vertex's coordinate
and a combined decode-order variation regressed. This evidence is from one
function with the stated compiler profile.
