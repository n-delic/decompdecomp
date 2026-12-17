---
title: Replaying commuted alpha addition in a native triangle
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Placing the packed blue term first in the addition changed register
allocation for the blue and alpha halfword. The same mirrored byte
supplied the low component and the channel expression kept its signed
right shift.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
independent linking measured 29,664 before the change and 29,644
afterward. The frame stayed at 0x198 and the candidate emitted
11,841 instructions in both cases. Of the five changed instructions,
the byte reload, arithmetic right shift, sum and halfword store gained
exact destination registers. The blue input to the left shift still
differed. The released `commute_mirrored_alpha_add` repair generated
the verified source exactly.
