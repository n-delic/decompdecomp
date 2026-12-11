---
title: Unaligned short-vector stack copies
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: unaligned_short_vector_copy
date: 2026-12-11
---

An N64 display-list builder reads three halfwords from a six-byte table entry.
It then copies eight bytes between stack slots using two `lwl/lwr` and two
`swl/swr` pairs. After a fixed-point transform it copies a second stack vector
into the first destination. The target reads the three components with signed
halfword loads after both copies.

The machine draft gave the stack halfwords separate scalar declarations and
cast two of their addresses to word pointers. The middle component appeared
uninitialized because m2c did not represent the overlapping word writes.
Declare three records with signed halfword components and a trailing halfword,
use halfword reads at byte offsets into the input table, and write the two
copies as record assignments. The exact judge on the saved function went from
784,780 to 664,758 under the profile above. This was a partial improvement on
one function. The compiler did not reproduce the full stack frame.

Giving all of the remaining named stack scalars volatile qualifiers worsened
a later candidate from 589,533 to 644,617. Sharing 544 same-typed scratch names
across otherwise separate switch arms worsened it to 655,712. Both were local
measurements under the same profile.
