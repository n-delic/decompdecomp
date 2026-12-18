---
title: Defer negation for a depth value already scoped to one vertex
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected triangle captured the second vertex's negated depth in
a signed halfword before writing its texture and packed colors. Its
only use was the final depth write. Capturing an unsigned halfword
from the same screen address and moving the negation to publication
preserved the read and all the vertex writes in source order.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
independent full linking measured 28,798 before and 28,738 after.
The target negates the depth after the texture writes and beside
the second packed color. That negation became exact and the
candidate instruction count stayed at 11,843.

The signed depth staging already present in this variant is the
precondition. The related raw depth staging repair starts from a
direct output store.
