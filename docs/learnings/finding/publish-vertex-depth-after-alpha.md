---
title: Publishing staged vertex depth after blue and alpha
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected overlay wrote a staged depth halfword and a packed blue and alpha halfword to distinct members of the same output vertex. Writing the packed color first and the staged depth second kept the input computations in place and matched the target's order for both stores.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score went from 42,257 to 42,237. Both candidates emitted 11,828 instructions with a `0x1D8` frame. Two previously misordered stores aligned. An independent compile reproduced the linked score and every diff row.

Changing the preceding vertex to keep signed depth bits and negate them when storing left the score unchanged. These are measurements from one renderer.
