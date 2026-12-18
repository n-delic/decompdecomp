---
title: Pack blue before a wrapped depth store
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected triangle in an N64 renderer writes depth inside a single-pass
`do while (0)` block. Compute the blue component's packing shifts after
the Y store and before that depth block. The BA store uses the staged
value after the original depth, texture, and RG stores. No vertex write
moves.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score moved
from 27,832 to 27,567. The blue right shift aligned with the target
schedule, and neighboring depth instructions moved in the linked
alignment. The number of exact aligned rows changed from 10,282 to
10,280. The frame stayed 0x198 bytes, and both candidates emitted
11,843 instructions.
