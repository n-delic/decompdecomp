---
title: A saved heap mark gets the lower saved register only when its one use carries a loop weight (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 184-instruction N64 loop over a placement table: each row saves a heap mark, builds an object, asks a callback what
to do with it (restore the mark on 2, add it to a list on 0 or with no callback). The app's judge scored each step.

The source change, and the measured result before and after:
- From a typed rewrite (945): the switch arms in the target's block order (1, 2, then 0) 945 -> 75; the byte buffer a
  callee fills sized `[0x28]`, not `[0x30]` (the target's frame is 8 smaller) 75 -> 55; `if (callback != NULL) { switch
  ... }` falling through to the shared add code, not `switch (callback != NULL ? callback(obj) : 0)`, 55 -> 45.
- The last rows were `$s6`/`$s7` swapped between the callback parameter (5 refs, 137 live) and the mark (4 refs, 112
  live): priorities .073 and .071. `do { restoreHeapMark(mark); } while (0);` weights the use, 45 -> 0.

Failed experiments that would otherwise be repeated: moving the model test or the count guard, a typed model record,
`-200` for `-200.0f`, if-chains for the switch, unprototyped or `u32` callees, `mode` holding the callback's result: none
changes the mark's live length, and none lengthens the callback's by the 4 insns needed. No library family other than
`call_one_shot_scope` reached 0 from 45.

What is controlled evidence and what is one function: one function. The `do { } while (0)` is scaffolding; a restore
macro in the original would explain it, which is a hypothesis.
