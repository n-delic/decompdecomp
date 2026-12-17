---
title: Exchanging the fog red and native S carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native draw arm captured texture S in a signed halfword before
decoding RGB565 red into a word local. Exchanging the two locals
kept the original evaluation order. Red stayed a signed value for
the fog calculation and converted to an unsigned halfword before
the packed shift. The unsigned packed texture input bounded the
scaled S value to 4080.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
independent linking measured 31,477 before the exchange and 30,753
afterward. The frame stayed at 0x198. The red decode shifted into
the expected register and restored the halfword spill at 0x96.
