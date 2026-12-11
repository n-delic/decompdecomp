---
title: Keep an indexed unsigned and signed halfword observation separate
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001)
evidence: observation
date: 2026-12-11
---

An N64 renderer loaded an indexed slot twice in succession. The first
observation was an unsigned halfword retained for the link. The second was a
signed halfword used for a strided row address. Each load rebuilt the same
symbol-plus-index address in the target. The compiler profile was SN64 GCC
2.7.2, `-G0 -mips3 -O1 -mgas -meb -mhard-float`.

The isolated linked score was 9511 with both source accesses spelled as
ordinary dereferences. That build emitted one signed halfword load and reused
its value. Qualifying the first dereference as `volatile u16` kept the unsigned
observation and left the second spelling as `s16`. This emitted the original
`lhu` followed by a direct `lh` and scored 8983. The live judge recorded 8983,
improving the saved 12136. The target witness matters because the source change
requires a separate observation at that address.

Qualifying both accesses scored 9678. It emitted two reads, but lowered the
second to `lhu` followed by sign-extension shifts. The 9511 build had the
target's 0x68 frame and the 8983 build used 0x60. These are controlled
comparisons of one function under the same compiler profile.
