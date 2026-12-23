---
title: call arguments read into locals before a store, and an element offset local
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

One 80-instruction N64 function: a loop over six groups that zeroes four slots, stores the group's index, makes an
object from one row of a settings table (nine arguments, five on the stack) and keeps the group's address in it.

The source change, and the measured result (the app's judge; exact, saved with `-g` added to the profile):

- Every table member the call takes is read into its own typed local before the `group.index = i` store. Written in
  the call, the stack-argument stores keep the later loads behind them. Under `-g`: 1786 inline, 350 with all eight
  locals, 1465 with only the four stack arguments, 1821 with one.
- `off = i * 0x124;` set in the loop, and the index store and the kept address written through
  `(Group *)((u8 *)groups + off)`: 50 -> 0. The register numbers were already right; the order in which the two
  table offsets are initialised and stepped was not.

Failed experiments: a `Group *` or table-row pointer local (700 to 2800), explicit byte offsets and a destination
pointer for all three tables (1901), the offset local only for the table (140).

This is one function; the reason given for the load order comes from its `.flow` and `.sched` dumps.
