---
title: Exchange overlay front T carriers before reuse
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected overlay in an N64 renderer captures the first T coordinate
in a block-local signed halfword and the second in a function-wide signed
halfword. The function-wide variable receives a fresh value for the
fourth vertex. Both front coordinates expand texture bytes by a factor
of 16 and fit in either carrier.

Exchanging the two captures and their first stores lowered the linked
score from 27,922 to 27,907. The first scale and both front stores gained
the target registers. A separate scale still differs in its register.
The 0x198-byte frame and 11,843 emitted instructions were unchanged.
The compiler flags were `-G0 -mips3 -O2 -mgas -meb -mhard-float`.

Keep the fourth coordinate's reassignment and store in place. The
repair checks that the two front values have no additional uses and
that the shared carrier receives the fourth value before its store.
