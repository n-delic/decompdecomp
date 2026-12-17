---
title: Exchanging two bounded blue halfword assignments
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Two adjacent vertices used separately decoded blue components, each
bounded to 0 through 248. Swapping the two halfword locals that hold
the values, including their packed reads, preserved both vertex
colors. The first vertex's store and reload then used the target
stack offset of 0xA6.

With sn-n64-272-0001 and flags
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking measured
29,980 before the exchange and 29,978 afterward. The stack frame and
emitted instruction count stayed the same. The second component moved
to 0x16E, while its target uses 0x166. All four changed instructions
were halfword accesses.
