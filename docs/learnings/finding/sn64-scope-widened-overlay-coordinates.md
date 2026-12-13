---
title: Arm-local overlay coordinates change spills in SN GCC 2.7.2
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

Three overlay switch arms in an N64 renderer each decoded the third vertex’s T coordinate through either a projected or a stored-texture path. Both paths initialized the signed 32-bit local before using it. Giving each of those arms its own local preserved every calculation and store.

The project judge saved 64,821 from 64,939 and the isolated judge reproduced 64,821. The compiler emitted the same 11,789 instructions. Its frame grew from 0x190 to 0x1a8 bytes, while the target frame is 0x190. The linked diff had fewer missing instructions and more stack differences. The 64,939 candidate remains an exact-frame comparison for further matching.

Splitting the variable in only one arm raised the score. Leaving the switched paths on a separate signed halfword local also raised the score.
