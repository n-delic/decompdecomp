---
title: Replaying native alpha operand order in the sibling triangle
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Placing the packed blue term first in the second vertex's addition
also worked in the sibling native triangle arm. The expression retained
the same mirrored alpha byte and the same signed shifts.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
a full linked comparison improved from 29,644 to 29,619. The byte
reload, both shifts, the add and the halfword store matched exactly.
The frame stayed at 0x198 and the candidate kept 11,841 instructions.
The released `commute_mirrored_alpha_add` repair generated the same C.
