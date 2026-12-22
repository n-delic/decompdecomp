---
title: A field store in a call's delay slot was written before the call (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 object initialiser of 56 instructions (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): a lookup call, a
null test, a store of its result to the object, a call that sets the object up, then a run of float field copies
and a last call. The target reads

```
sw   $s4, 0x0($s0)
jal  setup
sw   $zero, 0x1C($s0)      # delay slot
lwc1 $fv0, 0x10($s0)
```

The saved best (180) and its plain form (210) stored `0x1C` after the call, so the scheduler put the result's
store in the slot instead and every row from there was one place off.

The source change, and the measured result before and after (scores, the judge used):

reorg fills a call's delay slot only from insns before the call, so a store found in that slot was written above
it. Moving `*(s32 *)((u8 *)arg0 + 0x1C) = 0;` above `setup(arg0, ...)` in the plain form (the saved best's
`do { do { } while (0); } while (0);` fences opened): 210 -> 0 in the app's judge, byte-identical. With the fences
kept the same move is 260. decomp-repair `call_slot_store_before_call` now has a site for this cast-pointer field
store (RetroReversing/decomp-repair#4102); it offered only global stores (`%lo(G)` in the slot) before.

Failed experiments that would otherwise be repeated:

None by hand. Before the rule change no family of decomprepair 0.6.1124 (1184 families, including
`statement_slide`, `fence_unwrap_slide`, `diff_guided_store_slide`) offered the store above the call: they slide
statements only past independent statements, and a call is not one.

What is controlled evidence and what is one function:

One function. The delay-slot reading (reorg takes a call's slot only from before it) is general.
