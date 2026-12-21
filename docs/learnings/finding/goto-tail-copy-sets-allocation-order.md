---
title: A goto into a later case's tail is a copy of the tail: cross-jumping merges it after allocation
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 sound-effect update routine of 276 instructions (func_80007B54, an SDK sample audio manager's
style): a loop over 16 records with `switch ((u32)slot->state)`, where the playing/stopping cases either finish,
count, or stop the sound, and `case 4` sets the sound id and then stops it. SN GCC 2.7.2 `sn-n64-272-0006 -G0 -mips3
-O2 -mgas -meb -mhard-float`. The target has one `alSndpStop` call: the stop path of `case 1/3` jumps into the
middle of `case 4`. The constant 3 lives in `$s4` and the counter's `%hi` in `$s5`.

The source change, and the measured result before and after (scores, the judge used):

Written with `goto stop;` and a `stop:` label inside `case 4`, the layout was exact but `$s4`/`$s5` were swapped
(score 50, fast_judge with the profile above). explain_regs.py: the constant 3's pseudo had 5 refs / 108 live
(priority 0.093) and the counter address 5 refs / 104 live (0.096), so the counter was allocated first and took
`$s4`.

Replacing the `goto` with a copy of the tail (`alSndpStop(D_800233D0); slot->state = 3;` written in the arm, label
removed) gave 0. jump2's cross-jumping (after reload) merges the two identical tails back into one block, so the code
layout is unchanged, but allocation ran before the merge: the constant 3 now has 6 refs and wins `$s4`. So a single
shared tail in the target can be two copies in the source, and only the register order tells them apart.

Two more edits on the way there, for the same profile: a `volatile u16` counter (`D_8007B9B4++` in an arm ending in
a jump) keeps its `sh` out of the jump's delay slot, so the slot is filled from the jump's target instead (350 -> 50
before the tail copy); and the record type with `volatile` members keeps `lhu; sll; sra` for its `s16` fields
(`lh` otherwise) and stops the loop optimizer from folding the `id` loads into the callback pointer's giv.

Failed experiments that would otherwise be repeated:

Reordering `case 1:`/`case 3:`, `++` vs `+= 1`, `case 0:` with or without `default:`, and moving `i = 0` /
`D_8007B9B4 = 0` around the loop init all left the `$s4`/`$s5` swap (or made it worse).

What is controlled evidence and what is one function:

One function, exact in the app (profile applied by an exact `compiler_experiments` trial). The refs explanation is
read from the compiler's own allocation dump (passes.py / explain_regs.py), not a controlled test.
Repair requests: 1797891060-8896 (cross_jump_tail_copy for a goto into a later case's tail) and 1797891060-a6b4
(extern_volatile_global for a counter stored in a loop arm).
