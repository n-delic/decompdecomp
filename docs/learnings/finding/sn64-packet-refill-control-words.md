---
title: Sharing a scalar for a packet refill count and control words
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected quad refilled a graphics packet in two sibling branches.
Each refill set the remaining count and selected either a link word or
an end word. Assigning all three constants through one branch-local
unsigned word put the corresponding loads and stores in the target
register in both branches. The stores kept their original destinations,
values, and control flow.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
and recorded score went from 25,696 to 25,661. Both candidates kept the
0x198 frame and emitted 11,846 instructions. Twelve rows became exact
and five lost exactness, moving the exact count from 10,335 to 10,342.
Using separate constants for each store, or naming only the count,
tied the initial score on the same candidate.

The `stage_packet_refill_control_words` repair recognizes the refill
guard and the two opcode stores to the same packet word. The repair
checks the scalar type and uses a fresh local in each refill scope.
