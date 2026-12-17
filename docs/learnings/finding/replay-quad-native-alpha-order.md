---
title: Replaying native alpha operand order in a projected quadrilateral
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The same operand order used in the native triangles also worked for
the second vertex in a projected quadrilateral's overlay. Putting the
packed blue term first retained the mirrored alpha byte and both
shifts on the halfword.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
independent full linking measured 29,619 before the change and
29,594 after it. The byte reload from 0xEF, both shifts, the add
and the halfword store at offset 0x1E all became exact. The frame
and instruction count were unchanged. The released
`commute_mirrored_alpha_add` repair reproduced the accepted C.
