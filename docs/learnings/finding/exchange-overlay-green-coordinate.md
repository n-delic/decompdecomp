---
title: Exchanging overlay colors with earlier texture-coordinate stores
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected overlay uses an unsigned halfword for a decoded green channel and a signed halfword for a texture coordinate. The coordinate is written through a helper with an `s32` parameter before the packed color is written. Exchanging those two bindings lowered the linked score from 44,792 to 44,399.

Two subsequent red-channel exchanges paired the color with earlier coordinate stores. The first coordinate was stored through a halfword pointer and lowered the score to 44,083. The second coordinate was explicitly cast to a signed halfword and lowered the score to 44,018.

Every comparison used SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The candidates each emitted 11,827 instructions and used a `0x1D8` frame. Normalizing branch destinations showed 9,939 aligned instructions at the starting score and 9,951 after the three exchanges.

The RGB565 decodes are at most 252, and a texture byte times 16 is at most 4,080. Both values fit either binding. The coordinate helper receives the same signed-word argument after the exchange. The rewrite checks assignments, reads, and control flow in the affected switch arm before moving either binding.
