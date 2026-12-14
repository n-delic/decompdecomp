---
title: Reusing clamped fixed-point shade results
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

An N64 renderer multiplies each shade channel by a common scale and divides
by 4096 before capping the result at 255. Each signed word result is consumed
by its halfword assignment and clamp before computation of the next channel.

Reusing one signed word for a consecutive red, green, and blue group lowered
the saved byte-judge score from 63,595 to 63,225 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The source kept
the assignments, comparisons, and clamp bodies in their original order.
The two later clamp branches now use the target's branch polarity. The
register operands and delay slots still differ. The scratch judge reproduced
both live scores, with a `0x1a8` candidate stack frame in either case.

The individual reuse experiments scored 63,595 for the green result alone
and 63,405 for the blue result alone. Applying the same three-way reuse to the
preceding color group tied at 63,595. Giving a clamp's local store a volatile
type changed stack allocation and regressed in the cases tested. These
measurements describe one renderer under one compiler profile.
