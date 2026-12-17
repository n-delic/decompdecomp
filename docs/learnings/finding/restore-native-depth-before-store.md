---
title: Negating a staged native vertex depth at capture
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native vertex draw captured depth in a signed halfword local and
negated it at the final store. Moving the negation to the assignment
kept the screen read and the output store at the same positions in C.
The low 16 bits are the same whether the signed negation happens before
the halfword capture or at its sole use.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score improved from 35,244 to 34,684 in the same 0x198 frame. The depth
load, negation and store matched their target rows, as did the following
vertex pointer load. Packing the nearby blue value earlier instead
regressed to 35,329.

The `negate_native_depth_at_capture` repair uses the same sole-use
and independent switch-arm checks as the existing reverse rewrite.
