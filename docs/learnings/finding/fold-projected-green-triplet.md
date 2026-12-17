---
title: Folding the green copy before the final packed color mask
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Three projection branches decoded an RGB565 green component into a
word temporary and immediately copied it to a halfword. The adjacent
blue decode already reused the packed input for its final mask.
Writing the green extraction directly into the halfword in all three
branches preserved the source evaluation order and changed register
allocation.

With sn-n64-272-0001 and flags
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking measured
30,228 before the combined change and 30,194 afterward. The 0x198
stack frame and 11,840 generated instructions stayed the same. Five
more aligned rows matched. The temporary's separate use in a branch
with a different blue decode remained in place.
