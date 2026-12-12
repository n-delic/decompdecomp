---
title: A subrecord initialization call can precede the prefix stores
kind: finding
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-12
---

A 20-instruction initializer called a helper with a byte address at offset
0x18 of a global. Its saved C wrote two prefix words before the call. The
target formed the byte address in the call's delay slot and then wrote
the prefix words at offsets 0, 8, 4, 0x14, and 0x10 in that order.

The app judge went from 165 to an exact match after moving the call first,
retaining the byte base in a local for the call and later nonzero offsets,
and putting the prefix stores in target order. The offset-zero store
remained a direct access to the global. The score applies to the combined
edit. The extent and effective type of the entire global were not inferred.

The helper's direct stores start at global offset 0x1c, beyond the prefix
ending at 0x17. This establishes disjointness for those stores. A nested
call could still read or modify the prefix through another reference or
make the earlier state observable. Treat this as a target-guided edit
unless a transitive effect and alias analysis can justify changing the
relative call and store order.
