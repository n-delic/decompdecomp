---
title: Chaining mirrored alpha defaults across independent setup
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

Two projected-triangle paths initialized a private byte and unsigned word
to the same alpha constant. A second private byte mirrored the word. Two
unrelated packet-setup assignments separated the mirror from the last byte
initialization.

Chaining all three default assignments before the independent setup
recovered the source register of two constant loads. The isolated linked
score changed from 40,032 to 40,022 with
`-G0 -mips3 -O2 -mgas -meb -mhard-float`. The number of emitted
instructions and the 0x1d8-byte stack frame were unchanged. Reading the
same value from the earlier scalar or mirror after the setup tied the
baseline.

The register result is an observation from one renderer. The repair
requires a literal representable in each private destination and checks
that the intervening statements cannot observe the advanced byte write.
