---
title: Reuse overlay green and blue halfword carriers
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

An N64 renderer extracted the second overlay vertex's green and
blue components from the same RGB565 word into two unsigned
halfwords. A signed halfword used for green in a sibling overlay
was available through the receiving overlay. The masked green and
blue values both fit in 16 bits.

The source change put green in the available signed halfword and
put blue in the unsigned halfword vacated by green. It changed
the two decode destinations and their references in the packed
red/green store and the staged blue operand.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked judge score
fell from 23,633 to 23,629. The green spill and reload reached the
target offset `0xb6`, and the blue spill and reload reached
`0x166`. Every other comparison row stayed the same. The code
retained an `0x190` frame and 11,854 emitted instructions, with
10,481 aligned target instructions equal.

The stack result comes from one function. The Rust regression
uses an independent sibling carrier and checks that observing
the old carrier within the receiving overlay blocks the rewrite.
