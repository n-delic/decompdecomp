---
title: Exchanging RGB565 red and a texture remainder in a native quad
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-18
---

A MIPS N64 renderer stored an RGB565 red channel and a scaled texture coordinate in separate halfword temporaries. The texture coordinate came from an unsigned word reduced modulo 256 and multiplied by 16. The profile was `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

Exchanging the two complete assignments and their uses lowered the linked score from 25,521 to 25,486. Nine instruction rows became exact and two stopped matching. The gains included two texture shifts and both corresponding halfword stores in a sibling draw arm. The frame stayed at 0x198 bytes. An independent compile and link reproduced every recorded row.

Rotating the same values through the fog-alpha slot changed substantially more register assignments and increased the score. The measurements describe one renderer function. The Rust regression checks the generated source and rejects signed or escaped texture words, conditional truncation, and escaped halfword carriers.
