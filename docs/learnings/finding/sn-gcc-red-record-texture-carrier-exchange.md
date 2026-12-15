---
title: exchange a private red record member with a texture carrier
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native quad draw arm stored decoded RGB565 red in the sole unsigned
halfword member of a private record. A signed halfword held the
second vertex's scaled T coordinate. The channel mask and shift give
0 through 248, and scaling the texture byte gives 0 through 4080.
Both kinds of halfword represent both ranges and promote them to the
same integer values at the output expressions.

Swapping the four references that define and read the two values
preserved the decode and vertex store order. The linked score fell
from 55,129 to 54,929 with the same 0x1C8 frame and 11,810 emitted
instructions. The new allocation emitted the original red shift and
its halfword store at the expected stack slot. The corresponding swap
on an earlier source revision had regressed, before the neighboring
arms reused the blue and texture carriers.

The repair accepts a record whose only uses access its one member.
Its fixture also checks whole-record access, address escape, an
incompatible type and a peer arm that omits the initialization. The
linked score records one observation on an N64 renderer.
