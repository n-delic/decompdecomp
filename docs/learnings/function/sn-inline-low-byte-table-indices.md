---
title: SN GCC schedules two table reads with inline low-byte indices
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 routine used one local to carry a low-byte mask into two
table offsets of different scales. Its saved source scored 1820
under the original toolchain. Under the alternate assembler profile,
the archived source scored 20.

Writing the same mask at both use sites and dropping the local's
assignment produced score 0 under the alternate profile, which the
app applied per function. A single-site inline control tied 20.
Both loads keep the same index bits, scale, address, and order.
The masked input is an unchanged ordinary local between the two
uses, so duplicating the expression duplicates no memory read.
