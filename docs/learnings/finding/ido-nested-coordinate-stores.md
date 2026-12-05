---
title: IDO nested coordinate stores
kind: finding
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-05
---

An N64 coordinate setter needs its two argument shifts in argument order but
its two halfword stores in descending field order. Adjacent correct stores
scored 20. The historical score-10 source had the two values assigned to the
wrong fields, so that source was corrected before searching further.

Writing the correct stores as `p[5] = (p[4] = x << 8, y << 8)` scored 0. The
ordinary running-app judge confirmed all 18 linked instructions identical and
a subsequent summary recorded matched with score 0. The compiler profile above
was unchanged. No padding variables were introduced.

The two array indices name separate scalar elements and neither right-hand side
has a load, call, write or volatile access. The nested expression therefore
retains the same final values. A reusable repair must enforce those conditions
and preserve each value's association with its own element. It must not propose
swapping values merely because that produces a lower instruction score.

A bounded existing repair chain tried all 233 children without improving the
correct source. Typed parent/child records, signed or unsigned halfword fields,
and multiplying by 256 instead of shifting all stayed at 20. The other nesting
orientation scored 30. The floating-register flag flip does not compile under
this IDO profile.

This is controlled source evidence on one function, not a verified account of
IDO's temporary allocation or scheduling internals. A full rebuilt image was
not checked.
