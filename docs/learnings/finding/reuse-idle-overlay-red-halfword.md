---
title: Reusing a finished texture coordinate for projected overlay red
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected draw finished reading a signed texture coordinate before
its overlay decoded red. The RGB565 mask and shift bound the decoded
value to 0 through 248. Using that coordinate for the overlay decode,
then converting through the unsigned halfword and word types at the
pack, left the base draw and the packed value intact.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 29,440 before and 29,434 after.
Exactly two candidate instructions changed. The red spill and reload
both moved from stack offset 0x14e to 0xae. The store became exact and
the reload still used a different register. Trying another halfword
measured 35,454 from the same starting source.
