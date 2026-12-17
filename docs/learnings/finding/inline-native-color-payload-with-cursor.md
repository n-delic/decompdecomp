---
title: Inlining color packing through the second vertex cursor
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The second native vertex in a shared draw path packed two color halfwords with
an inline helper and then stored depth. Capturing the output vertex pointer in
a block and spelling out the helper's arithmetic restored several instructions
around the color stores. Both color halfwords and depth were still written in
the same order. The signed texture carrier used in the blue calculation needed
an explicit unsigned halfword cast to preserve the helper's argument conversion.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, this change lowered the
independently linked score from 37,793 to 37,603 in one N64 draw function.
The stack frame stayed at 0x1a8. Capturing the output pointer while keeping the
helper tied the original score.
