---
title: exchange green and blue halfword carriers across vertex stores
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

An RGB565 decoder stored green in an unsigned halfword local and blue
from another vertex in a signed halfword local. The green mask and
shift yield at most 252, while the blue mask and scaling yield at
most 248. Either halfword holds either value and promotes it to the
same integer.

Exchanging the two assignments and the two consuming reads in one
native quad arm lowered the linked score from 54,241 to 54,001. The
green value still fed a packed red/green store. The blue value still
fed the packed high byte of a later blue/alpha store. The stack
frame stayed at 0x1C8.

The rewrite checks that both initialized lifetimes stay private to
the switch arm. The linked result is an observation on one renderer.
