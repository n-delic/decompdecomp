---
title: KMC -g: a middle call argument in a local of its own is shifted first
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 33-instruction N64 palette conversion loop calls `f((c >> 11) & 0x1F, (c >> 19) & 0x1F, c >> 27)`. The target
emits `srl $a1, $a2, 19` before `srl $a0, $a2, 11`. Under `-g` the arguments written in the call are evaluated first
to last; `g = (c >> 19) & 0x1F;` as a statement before the call gives the target's order.

Measured (app judge, isolated): saved best (m2c cursors, a `u8 frame[8]` pad) 255 under the project's `-O2`, 95 with
`-g`. A plain `for (i = 0; i < n; i++)` indexing both arrays is 20 under `-g` (only the two `srl` rows) and 0 with the
local, with no pad: the frame follows from `-g`. Breaking the call's line between the arguments changes nothing (20).

From the saved best under `-g`, the library's `loop_ref_weight_fence` then `temporary_hoist` also reach 0, so the gap
for the permuter is judging library children under the `-g` profile, not a rewrite. One function.
