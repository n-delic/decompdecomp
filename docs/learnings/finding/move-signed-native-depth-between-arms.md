---
title: Move a signed depth lifetime to a sibling native vertex branch
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A native quad captured negated depth in a signed halfword that
also served as a color channel. Capturing raw Z separately gave
the quad the desired late store, and changed register allocation
and range analysis for the color channel. The signed halfword
could still hold the immediately published depth of a triangle
in an independent switch arm.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
the full linked score moved from 28,666 to 28,656 when both
changes were made together. Localizing the quad depth alone
scored 29,796. A separate test that reused the signed value in
the sibling quad tied the initial score. The two depth
reads and the output values stayed at their original points.
