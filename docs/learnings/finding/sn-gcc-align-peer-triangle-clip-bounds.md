---
title: Align seeded clip bounds in sibling triangle arms
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

Two arms of an N64 renderer calculate the near and far depth of a triangle,
scale both bounds, and clamp the visible interval before projection. One
arm seeded the lower bound with the second depth and kept it in a member
of a union. The sibling seeded it with the first depth and compared the
staged upper and lower bounds.

Giving both arms the sibling's seed order and lower-bound local lowered
the isolated linked score from 58313 to 58278. Seven register operands
now match in the changed interval. The signed bounds and clipping
thresholds are identical. The old field and reused local each
need a fresh assignment at the start of every arm that reads them.

Backing the shade channels with records or adding them to projection
scratch did not improve this candidate. Those trials are independent of
the scalar depth-bound selection.
