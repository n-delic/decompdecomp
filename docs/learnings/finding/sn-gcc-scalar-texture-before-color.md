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

The same scalar S address reduced the isolated linked score from
57752 to 57622 in a peer quad. That vertex reads its screen position
through a local pointer and publishes T, S, both colors, then saved
depth. The linked diff shifted several alignments and has one fewer
exact row overall. The emitted length stayed at 11805 instructions.

An alternate T, colors, S source order scored 57707. Combining that
order with the scalar S address scored 57952 under the same profile.
