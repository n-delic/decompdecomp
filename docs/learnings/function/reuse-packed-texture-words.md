---
title: Reusing two packed texture inputs across sibling face cases
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

Two native quad cases of an N64 renderer read the same three packed
texture words before splitting each into scaled S and T coordinates.
Reusing the second and third unsigned-halfword locals across the cases
reduced the live byte-judge score from 60,709 to 60,469 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. Each case
assigns both words before extracting its coordinates.

Reusing all three words reached 60,479. Reusing any single word or
reusing either of the other two pairs regressed from 60,709. Keep the
second and third reuse edits together when testing this shape.
