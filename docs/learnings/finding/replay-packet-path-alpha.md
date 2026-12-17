---
title: Replaying the delayed alpha default on a different frame layout
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Two packet reservation paths set the same default opacity. Separating
the third vertex's byte assignment from the first vertex's chained
assignment let the second path publish that byte after the second
vertex's opacity was mirrored. There were no intervening reads of
the third vertex's byte.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 29,669 before the change and 29,664
afterward. The frame stayed at 0x198 and the candidate still emitted
11,841 instructions. Four constant-loading instructions changed and
one reached the target S5 destination. Applying the change to the
other path, or to the corresponding path of the sibling arm, scored
29,679. The released `delay_packet_path_alpha_commit` repair
reproduced the accepted source exactly.
