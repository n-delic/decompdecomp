---
title: Sharing a projected halfword with native triangle blue
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

An already shared signed texture halfword also stores decoded blue in
two native triangle arms. Each arm writes a fresh RGB565 component in
the range 0 to 248 before its only read in the packed blue and alpha
store. Its previous unsigned halfword remains in use in other arms.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, this reuse changed the
linked score from 39,079 to 38,436. The frame stayed at 0x1a8 and the
compiler emitted two more halfword stores and two more halfword
loads. Reusing the same carrier in two other native arms individually
scored 39,219 and 61,830. The result is from one renderer and its
linked judge.
