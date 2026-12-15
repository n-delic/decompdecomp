---
title: exchange a blue payload carrier with a later high texture byte
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native renderer passed an RGB565 blue value by value to a helper
that wrote two packed color fields. A later vertex read its S
coordinate from the high byte of an unsigned texture word scaled
by 16. The blue value is at most 248 and the coordinate at most 4,080.

Exchanging the two independently initialized halfword carriers and
their sole reads lowered the linked score from 53,077 to 53,004.
Both values fit in either halfword and keep their integer promotions.
The stack frame stayed at 0x1C8.

The fixture covers the addressed output fields, the plain value
argument and the later coordinate store. The linked score is an
observation on one renderer.
