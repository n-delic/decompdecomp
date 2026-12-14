---
title: Interleaving projected texture reads with disjoint halfword writes
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

A projected quad overlay in an N64 renderer writes texture halfwords
into a scratch record and reads each byte back scaled by 16. Moving
the first four byte reads before the halfword writes at byte offsets
4 and 6 reduced the live byte score from 59,908 to 59,883 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

The moved reads cover offsets 0 through 3 and only assign local
scalars. The halfword writes at offsets 4 and 6 retain their order,
and the halfword at offset 2 is written before either of its bytes
is read.
