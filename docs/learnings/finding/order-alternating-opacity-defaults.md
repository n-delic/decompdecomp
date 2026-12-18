---
title: Order alternating opacity byte defaults
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A native triangle fallback alternated private scalar opacity assignments
with fields of private opacity records. All four destinations received
the same byte literal.

Exchanging the middle record and scalar assignments put the two
scalar writes first. With
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked
score dropped from 28,430 to 28,420. The two loads of the default literal
now used the target registers in order. The four output byte values and
every other linked comparison row stayed the same. Both builds emitted
11,843 instructions.

The previous record-first interleaving rule had also improved a sibling
triangle path from 28,440 to 28,430. The alternating form uses the same
distinct-storage and common-literal checks.
