---
title: Packing blue between a vertex depth read and its write
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected vertex kept its depth and texture stores in the same order.
Capturing the unsigned depth separately let the blue packing expression
run between the read and the depth write. The packed value was saved for
the later blue-alpha store. The blue input was a non-escaping local.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 33,213 before the change and 32,958 after it. The arithmetic
right shift in the blue packing matched before the depth negation.
The repair recognizes the scoped texture writes and the bounded alpha
expression at the later store.
