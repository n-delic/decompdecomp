---
title: Reuse an unsigned native blue halfword across draw paths
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

A native quad already uses an unsigned halfword for a packed blue
channel. A sibling triangle arm decodes its third RGB565 blue into
a different unsigned halfword and shifts it directly into BA.

Use the quad's halfword for the triangle's blue definition and packed
consumer. Both decode forms produce values from 0 to 248. The
halfword is idle in the triangle arm, which starts a new lifetime
without changing the packed shift.

With SN GCC 2.7.2 (sn-n64-272-0001) and
-G0 -mips3 -O2 -mgas -meb -mhard-float, the two identifier changes
lowered the linked score from 22,467 to 22,462. The triangle's blue
decode and high-halfword shift both used the target's FP register.
The emitted instruction count stayed at 11,854. The previous
registry generated 1,081 proposals without this source.
