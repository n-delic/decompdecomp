---
title: Reading the byte mirror after scalar-first alpha initialization
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Both packet branches in a projected-quad renderer assigned the same default
alpha to a private word and copied it to a private byte member. Nothing
changed either value before the first vertex color store.

Using the byte member at that store restored the target unsigned byte load
from the alpha slot, with a different destination register. With
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score
improved from 40,022 to 40,016. The frame stayed at 0x1d8 bytes and the
candidate emitted one fewer instruction overall.

The released repair handled byte-first initialization. Extending the same
flow checks to scalar-first branches reproduced this candidate. The
register and linked-score results are observations from one renderer.
