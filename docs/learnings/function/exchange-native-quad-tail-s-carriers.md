---
title: Exchange two native quad S texture carriers
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

The third and fourth native quad vertices decode their texture S
coordinates from the high bytes of different unsigned halfwords.
The third writes S directly and the fourth passes it to an inline
vertex writer. Exchange the two halfword locals at their captures
and their respective consumers. The T decodes and the writer's other
arguments keep their values.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the original linked score
fell from 22,858 to 22,838. The two decode instructions and the two
S stores became exact. Those were the only changed comparison rows.
The 0x190 stack frame and 11,854 emitted instructions stayed the same.

The earlier rule accepted two direct stores and an adjacent pair
of plain scalar coordinate captures. This input includes a member
assignment for one T coordinate and an inline call for the later S
store.
