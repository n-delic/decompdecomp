---
title: Reusing the base green halfword in the overlay
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay decoded an RGB565 green component into a signed
halfword. The base draw had already finished reading a different
halfword used for its own green component. Reusing that local for
the overlay kept the decoded value in the range 0 through 252 and
preserved the unsigned conversion at the packed output store.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 32,585 before the reuse and 32,584 after it. The only changed
aligned instruction stored the overlay green value at the target
stack offset, `0xbe` instead of `0xb6`.
