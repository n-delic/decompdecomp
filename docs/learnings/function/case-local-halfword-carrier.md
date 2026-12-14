---
title: Narrowing an initialized shade carrier in one switch arm
kind: function
compiler: SN64 GCC 2.7.2 build 0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
families: narrow_case_halfword_carrier
date: 2026-12-14
---

An N64 renderer kept a signed word local for a red shade channel across
several switch arms. Each arm assigned the channel before reading it, and the
value was dead at the switch exit. In one arm, the only assignment already
cast the decoded channel to `u16`, and the output packed it with a left
shift.

Declaring a `u16` local of the same name at the start of that arm kept
the assigned value and integer promotion at each use. The ROM judge score fell
from 64,252 to 64,111. Applying the same declaration to a candidate with the
target's stack frame moved its score from 64,530 to 64,389.

An `s32` local in that arm scored 64,800 from the 64,252 baseline.
Narrowing the adjacent arm together with it scored 64,596. Those results
measure this renderer's allocation and spill decisions.
