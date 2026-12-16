---
title: Reusing a dead signed halfword for vertex depth
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

In a native quad renderer, an outer signed halfword carries a decoded color component through the first vertex's packed red/green write. The same renderer stages negated depths in a separate word local. Its fourth-vertex helper takes a signed halfword depth by value.

Assigning the fourth negated depth to the now-dead halfword, with the original final conversion applied at assignment, lowered the full-function link-and-compare score from 50,381 to 49,877. The compiler was SN64 GCC 2.7.2 as0001 with `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The frame stayed at `0x1C0` and the instruction count rose from 11,814 to 11,817. The first vertex's color write regained the target's left shift and arithmetic right shift in place of a single left shift. The two source registers in that region still differ.

Reusing a second dead signed halfword for the third vertex’s direct depth store lowered the score from 49,877 to 49,652. The frame grew to `0x1E0` and the instruction count rose to 11,819.

Widening the third texture coordinate alone scored 51,217. Sharing a halfword with one projected input workspace scored 53,206 in the native quad. Several other hypotheses about the earlier reloads also regressed. The existing local-reuse proposals did not reproduce the final-depth handoff.

The repair checks the signed and unsigned widths, the final halfword conversion, and the halfword's independence across switch arms. Escape, other reads, and jumps that can bypass initialization prevent reuse. The linked score is an observation on one renderer.
