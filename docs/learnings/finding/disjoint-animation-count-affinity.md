---
title: Sharing disjoint loop counts restores an animation call's argument register
kind: finding
compiler: SN N64 GCC 2.7.2
evidence: observation
date: 2026-12-11
---

In a 1,372-instruction N64 state machine, two disjoint animation loops each initialized
a signed word count, calculated a phase, and reloaded the count on their backedge.
The app judge used `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`.

The saved score was 25. Assigning the final unsigned sum back to its input produced
`addu a3,a3,v0` in the call's delay slot. GCC's `expand_binop` prefers the operand
that is also the result target as the first input of a commutative operation.
Passing the sum directly avoided that self-target in the source, but changed the
registers of the surrounding count and phase operations and scored 80. Sharing the
same ordinary `s32` count local across the two loops gave 20. Each loop still
initialized and reloaded its count at its original points. This produced the target
`addu a3,v0,a3` in the original call delay slot, with all 1,372 instruction positions
and three dispatch-table payloads preserved. The running app independently accepted
25 to 20 with this source.

Other controls help isolate the result. Adding `-g` to the saved 25 source tied its
score. The distinct SN 2.7.2 `0004` and `0006` C frontends scored 25,347 and 26,142
with the same flags and shifted all three tables. Computing the complete phase
separately in the original arms produced the desired operand order earlier in the
instruction stream, leaving a literal in the call's delay slot.

Four encodings still differ at the successful byte store and the later load-and-test.
An independent byte local spilled, but altered the frame and register roles. An
exact donor's ordinary byte stays in QI mode until reload, which supplies the
scratch register for its store. With the addressable byte in the score-20 source, GCC expands
through a separately allocated word at the remaining sites. These observations
come from one state machine and a matched donor. The
original source and an automated repair remain open.
