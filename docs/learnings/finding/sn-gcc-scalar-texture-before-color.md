---
title: Write a texture halfword through its scalar address before color
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

The third vertex of a native quad saves depth, writes S and both
color halfwords, and then publishes depth and T. Replacing the S
member lvalue with its scalar halfword address at byte offset 8
kept the stored value and changed compiler scheduling in the
linked output.

The isolated linked score decreased from 57907 to 57752. The
measured output window gained one equal instruction, from 35 to 36,
while both builds still emit 11805 instructions. This is a separate
store run from the variant where depth is written before T and S.
