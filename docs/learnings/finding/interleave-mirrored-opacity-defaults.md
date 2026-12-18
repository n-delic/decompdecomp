---
title: Order interleaved opacity byte defaults
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A native quad's fallback path initialized four independent opacity bytes
to `0xB0`. Two were fields of private byte records and two were private
scalar bytes. The first record assignment was followed by both scalar
assignments and the second record assignment.

Exchanging the first record assignment with the later scalar assignment
kept the middle scalar and trailing record assignments in place. With
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score
went from 28,442 to 28,440. The adjacent stores to `0xf7(sp)` and
`0xef(sp)` then matched in both order and register. Every other comparison
row stayed identical, including the later reload-register choices.
Both builds emitted 11,843 instructions.

This observation covers one fallback path. The repair checks that the
destinations are distinct private byte storage and that all four literals
have the same value.
