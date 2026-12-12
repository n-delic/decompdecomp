---
title: SN64 can reverse two adjacent binary64 division stores
kind: finding
compiler: SN64 GCC 2.8.1 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-12
---

A vector normalization routine read three binary64 components, computed a common
divisor from a binary32 square root, then divided and stored each component in
place. Under this profile the app's compiler trial scored 40 with C assignments
at byte offsets 0, 16, 8. Swapping only the adjacent assignments at 16 and 8
produced a byte-identical match (score 0). The matching source order was
0, 8, 16, and the emitted division/store order was 0, 16, 8.

Each statement reads and writes one distinct eight-byte range of the same
object. The divisions can still raise floating-point exceptions. With trapping
or a handler that observes partial stores, changing their order can change the
observable behavior. The compiler profile alone gives no guarantee about the
runtime exception mode. Keep this as a manual scheduling result unless the
floating-point environment and the independence of all accesses are established.
