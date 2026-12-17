---
title: Reusing a signed halfword for a clamped green path
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

One projected triangle arm used an unsigned halfword to decode,
scale, clamp, and pack an RGB565 green component. A signed halfword
already held the green component in other arms. Reusing it in this
arm preserved the signed input to scaling. Casting its low halfword
back to unsigned preserved the addition at the packed output store.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 32,584 before the reuse and 32,441 after it. The edit
restored stores and reloads at stack offset `0xbe` and restored the
clamp's branch and delay slot. Other register assignments also
shifted. Moving the second and third green components together scored
44,016.
