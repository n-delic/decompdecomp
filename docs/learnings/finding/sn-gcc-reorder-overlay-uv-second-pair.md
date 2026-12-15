---
title: Swap the second pair of interleaved overlay texture reads
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

One projected overlay decoded four independent texture bytes between scratch
halfword writes. Reading byte 3 before byte 2 reduced the isolated linked
score from 58734 to 58724. The earlier reads of bytes 0 and 1 and the
surrounding writes kept their positions.

The projected texture repair offers this sibling order under the same
field macro, byte layout and independent scalar guards.
