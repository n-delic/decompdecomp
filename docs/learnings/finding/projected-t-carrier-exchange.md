---
title: Exchanging two projected texture coordinate carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected quad draw staged the first two T coordinates in separate private
signed halfwords. The register allocator gave the shift result for the first
coordinate the register used for the second in the target. Exchanging the
two local names at both capture and use sites kept each texture byte and
output store in its original position. Both values were initialized on entry
to the draw block and had no other uses in the arm.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score improved
from 39,379 to 39,369. The first coordinate shift and halfword store matched
the target exactly. The second coordinate retained a register mismatch.
Both candidates emitted 11,829 instructions in a 0x1d8 frame.

The repair recognises two consecutive T stores through the same cursor and
checks that each value stays within the block where it is initialized.
