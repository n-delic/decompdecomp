---
title: Giving a vertex depth store its own scope
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A straight-line vertex write stored a negated, narrowed depth before
two texture halfwords and the two packed color fields. Putting only the
depth assignment in a single-iteration `do { ... } while (0)` block
preserved its evaluation and store order in C. The compiler scheduled
the negation and depth store earlier in the generated code.

With sn-n64-272-0001 and flags
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking measured
30,446 before the change and 30,276 afterward. The two packed color
stores and the later vertex-cursor update matched their target rows
after the change. The frame stayed at 0x198. The shift that prepares the
second packed color still differed, and the target uses a 0x190 frame.
