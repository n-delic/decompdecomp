---
title: Scoping two scalar vertex texture halfword stores together
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Wrapping the third projected vertex's adjacent S and T halfword
stores in one single-iteration block left the writes and their order
unchanged. It changed scheduling near the later color stores and
matched the cursor arithmetic before the overlay branch.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 34,018 before the change and 33,868 after it. Applying the same
scope to the second projected vertex alone scored 34,288. The repair
can propose either location independently.
