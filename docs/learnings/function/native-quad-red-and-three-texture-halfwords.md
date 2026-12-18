---
title: Rotating native quad red and three texture coordinates
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-18
---

A MIPS N64 renderer kept one RGB565 red channel and three scaled texture coordinates in separate halfword temporaries. The texture inputs were unsigned packed halfwords. The profile was `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

Rotating the four complete producer and consumer pairs lowered the linked score from 25,346 to 25,336. The first S and second T shifts and stores became exact, and the second S shift and store changed registers. The frame stayed at 0x198 bytes. An independent compile and link reproduced every recorded row.

A three-value rotation that kept the first S in its previous carrier tied the original score. These are observations from one renderer function. The Rust regression checks the four-way proposal and rejects a signed packed input, an escaped local, and a coordinate used outside the expected pair.
