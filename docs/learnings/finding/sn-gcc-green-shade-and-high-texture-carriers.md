---
title: exchange RGB565 green and the high texture byte across vertex stores
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native quad renderer decoded RGB565 green into an unsigned halfword
and the high texture byte into a signed halfword. The green expression
produces 0 through 252. Scaling the high byte of an unsigned halfword
by 16 produces 0 through 4,080. Both carriers preserve either value
and its promotion into the packed color or texture store.

Exchanging the assignments and their sole reads in one switch arm
changed the linked score from 54,449 to 54,241. The green value fed
the packed red/green store, and the later texture value went to an
inline vertex writer. The frame stayed at 0x1C8 and the build emitted
11,810 instructions.

The repair checks that the texture input is an unsigned halfword and
that the two carriers are private and separately initialized in
other arms. The linked comparison is an observation on one N64 renderer.
