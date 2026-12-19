---
title: Exchange adjacent overlay green halfwords
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

An N64 renderer gathered RGB565 colors for an overlay before drawing
its vertices. Two unsigned halfword locals carried the green values
into adjacent red/green stores. Both locals were live at once.

The source change exchanged the two local names at both green
decodes and their corresponding packed stores. With SN GCC 2.7.2
`sn-n64-272-0001` and `-G0 -mips3 -O2 -mgas -meb -mhard-float`,
the linked judge score fell from 23,634 to 23,633. The first green
store moved from stack offset `0x166` to the target's `0x9e`.
The second green's spill and reload moved to `0x166` while their
target offset was `0xb6`. This run retained the `0x190` frame and
11,854 emitted instructions, with 10,477 aligned target instructions
equal.

Reusing an idle green halfword works in a sibling overlay with a
single carrier. In this arm, the desired binding already carried
the next green value, so the successful candidate exchanged both
complete lifetimes.

The score and stack offsets come from one function. The Rust fixture
exercises the exchange with two independent greens and rejects an
additional use or an intervening vertex increment.
