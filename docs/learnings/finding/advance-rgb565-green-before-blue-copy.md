---
title: Committing staged RGB565 green before the blue copy
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected triangle decoded green into a word-sized temporary, then
decoded blue and copied it into its draw halfword. The green temporary
was narrowed into a separate halfword after those two blue statements.

Moving the green assignment directly after its decode kept all five
values and the order of the two blue statements. With
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked judge
improved from 40,616 to 40,177 with the same 0x1d8-byte frame. The packed
load used a0, and the green mask and shift used v1 and t1 as in the target.
The following green write still went to a register where the target used
a stack halfword.

The affected source had private scalar destinations and one sampled packed
input. This register result is an observation from one renderer, with
regression tests for aliasing, volatile storage and intervening control flow.
