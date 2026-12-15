---
title: exchange blue with green carried into a later vertex writer
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native renderer decoded a blue channel into a signed halfword and
a later green channel into an unsigned halfword. The blue value fed
the high-byte computation of a packed store. The green value was
passed by value to the inline writer for another vertex.

Exchanging the two assignments and their sole reads lowered the linked
score from 53,316 to 53,077. Blue is at most 248 and green is at most
252, so either halfword preserves both values and their promotions.
The frame remained 0x1C8.

The repair checks the initialized lifetimes and excludes macros at
the writer call. The linked score is an observation on one renderer.
