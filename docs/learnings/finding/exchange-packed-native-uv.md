---
title: exchange packed native uv
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-18
---

A native quad branch in an N64 renderer unpacked the high and low bytes of
one unsigned 16-bit texture word, scaled both by 16, and stored them as
the S and T halfwords of one output vertex. Both scaled values are in
0..4080. The branch used a signed 32-bit local and an unsigned 16-bit local
to carry those values.

Exchanging the two locals at both captures and both stores preserved the
values at the output and changed the register assignment. The linked
judge score fell from 24,886 to 24,876. Two aligned instruction rows became
exact. The emitted instruction count stayed at 11,847 and the frame stayed
at 0x190. An independent compile reproduced every comparison row.

Renaming one coordinate to a third local in isolation raised the score to
about 61,000. The paired exchange above is a single-function observation.
The repair's unit fixtures check where the source rewrite applies.
