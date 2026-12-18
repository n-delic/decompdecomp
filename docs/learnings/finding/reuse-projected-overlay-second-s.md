---
title: Reuse the second projected S coordinate in the overlay draw
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-18
---

A projected quad publishes its second S coordinate in the base draw and
again in the overlay draw. Each phase reads an unsigned texture byte
from scratch storage and scales it by 16. Assign both values to the
arm-local signed halfword already used by the base draw. The overlay
assignment starts its own lifetime. Remove the former overlay
declaration when its two references have moved.

In a sibling projected arm, publish the adjacent BA and RG halfwords in
that order. Their packed values come from local color values and an
unescaped local alpha record, so the stores can exchange places.

Together, the edits improved the linked score from 24,977 to 24,886 in an
N64 renderer. Both candidates emitted 11,847 instructions and used a
0x190-byte stack frame. Exact aligned instructions rose from 10,396 to
10,400. Reusing the S coordinate by itself tied the 24,977 baseline.

The Rust proposal checks both uses of the same scratch offset, the
lifetime of the signed halfword, and the texture writers. It also checks
for control-flow edges into either edited region before it combines the
coordinate and store-order edits.
