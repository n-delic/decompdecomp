---
title: exchange native red green carriers
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native draw arm captures an RGB565 green component in one unsigned
halfword and a later vertex's red component in a second halfword.
The green feeds the low part of a packed color store. The red feeds
a shifted temporary for another store.

Exchanging the two halfword bindings in that arm lowered the linked
ROM score from 55,892 to 55,647 with the flags above. Each replacement
moves both the decode assignment and its consuming read. Each halfword
has exactly one write and one read in the selected arm. The packed
input loads, channel extraction expressions, and output order remain
the same.

Reusing the green carrier in two other native arms produced 58,408
and a smaller frame. Reusing it in a third arm scored 59,310. The
existing overlay exchange proposals did not offer the native pair.

The linked result is an observation on one N64 function. Synthetic
coverage exercises the four binding changes and rejects extra reads
in the selected arm or a missing initialization in a different arm.
