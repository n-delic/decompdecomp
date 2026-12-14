---
title: list node pending to current field readback
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 52-instruction N64 list-node handler (C++ output: a virtual call `node->vt->fn(node + vt->delta)` and an m2c
scratch array `void *t[11]` for the inlined helpers' stack temporaries). It unlinks the current node, moves the pending
node into the current field, clears the pending field and calls the new node's virtual method. Profile above (the
function's own); KMC 2.7.2 and SN 2.7.2 score far worse.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, confirmed by the app's `compile_and_diff`:
1. 113 -> 110: the scratch array's copies retargeted. The target stores the first copy in `t[8]`'s slot and, after
   the call, reloads `t[6]` into `t[4]`: `t[4] = t[2]; ... t[8] = t[4];` became `t[8] = t[2]; ... t[4] = t[6];`.
   Which slot holds which copy is free in the source (the array is only addressed at `&t[10]`); only the frame offsets
   show it, and a slot read after a call is a reload, so its source slot is a byte too. decomp-repair
   `scratch_slot_rename` (slot exchange plus an equal-valued slot read, one child).
2. 110 -> 0: `n = a[6]; a[6] = NULL; a[5] = n; if (n)` written `a[5] = a[6]; a[6] = NULL; n = a[5]; if (n)`.
   The target loads into `$v0`, copies to `$v1`, tests `$v1` and stores `$v0` in the delay slot. cse
   (`make_regs_eqv`, gcc-2.8.1 cse.c) makes the older register the class head unless the new one lives beyond the
   extended block, so every spelling with a local copy had its test and uses rewritten to the loaded register and the
   copy folded. The read-back of the stored field is a new pseudo set from the field's known value: the copy stays and
   is the one tested. decomp-repair `field_transfer_readback` (#3217, written in parallel by another session for a
   sibling) proposes exactly this from step 1's child.

Failed experiments that would otherwise be repeated:

- Copies through a local in every order, a second temporary, the assignment inside the condition, an inline helper
  for the pop and for the virtual call: 110 (no copy) or 10 (copy kept, test on `$v0`).
- A multi-set local holding the load (`vt`, reused for the vtable) keeps the copy (10) but stays the cse head.
- A `do { } while (0)` around the copy splits cse1's block (its LOOP_END note) but cse2 runs after loop and ignores
  it: still 10.
- Other profiles: KMC 2.7.2 980-1090, SN 2.7.2 1300-1410.

What is controlled evidence and what is one function:

One function. The cse head rule is read from the gcc-2.8.1 source (the SN build has none); the field read-back working
for that reason is a hypothesis consistent with the dumps (`.cse2` shows the test rewritten to the loaded pseudo in
every local-copy form).
