---
title: IDO 5.3 -O1: a display-list cursor copy taken before the step belongs on its first use's line
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-20
---

What the function (or case) looked like and the exact compiler and flags:

A 202-instruction display-list builder in an N64 puzzle game, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul` (the function's own profile, unchanged). It writes eleven commands through m2c's per-command slot
pointers (`spNN = p; ... p += 8;`), the same shape as its matched neighbour just before it. The saved best scored 60 with
one row: the target's `sw $s1, 0x24($sp)` (the eighth slot's copy of the cursor) sits after the `addiu $s1, $s1, 8` and
in the middle of the next word's computation, ours right after the seventh slot's `sw $s1, 0x28($sp)`. The saved best
had `sp28 = p; sp24 = p;` on adjacent lines before the `p += 8`, so both slots held the same address: not the game's
program, but the same instructions in another order, so the judge counted only a reorder.

The source change, and the measured result before and after (scores, the judge used):

`sp24 = p;` removed from beside `sp28 = p;` and written after the step, on the line of its first use, as the matched
neighbour writes its packed commands: `p += 8;` / `sp24 = p; M2C_FIELD(sp24, s32 *, 0) = ...;`. `fast_judge.py`
60 -> 0, confirmed by `setup.py try` (the app recorded the match). IDO's as1 schedules by source line
(`same_line_run_offset_layout` has the evidence), so the copy's store is scheduled with that line's computation.
decomp-repair `cursor_copy_after_step` offers the moved-and-joined child first and the own-line form second.

Failed experiments that would otherwise be repeated:

- The copy moved past the step on a line of its own (`p += 8;` / `sp24 = p;` / `M2C_FIELD(sp24, ...)`): still 60.
- `prove_chain.py --families all --children 40` on the saved best: no child of 400 judged (of 2061) improved on 60.

What is controlled evidence and what is one function:

One function. The as1 line-scheduling rule it relies on is measured on several functions (see the family's docs).
