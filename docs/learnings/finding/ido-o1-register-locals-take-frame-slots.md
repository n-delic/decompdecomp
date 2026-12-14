---
title: ido o1 register locals take frame slots
kind: finding
compiler: ido-5.3 -O1
evidence: observation
date: 2026-12-14
---

A 207-instruction round-setup function of an N64 puzzle game, `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`. Saved best scored 14: every differing row was a stack offset, frame 0x40 against the target's 0x38.

A `register` local still takes a 4-byte frame slot, in declaration order, the first declared highest. The source was
`register s32 i; register s32 j; u8 dummy[4]; u8 a30[4]; u8 a2C[4];`. The target has `a30` at 0x30 and `a2C` at 0x2C
in a 0x38 frame, so one counter is declared above the arrays and one below: `register s32 i; u8 a30[4]; u8 a2C[4];
register s32 j;` with `dummy` removed scored 0.

When the frame is 8 bytes too large, don't keep resizing the unused local: remove it and move a counter. Without
`dummy` the six orders of the four declarations (`i`, `j`, `a` = `a30`, `b` = `a2C`) scored `iabj` 0, `jabi` 95,
`iajb` 450, `aibj` 600, `abij` 1050, `ijab` 1050. So removing `dummy` alone (`ijab`, 1050) is far worse than the 14 it
starts from, and single edits don't get there. decomprepair `unused_local_home_reseat` offers the drop and the move
as one child.

Controlled: the six orders above. One function: the slot rule is measured here and on the case recorded in
decomprepair `array_declaration_depth`; IDO's source is not available.
