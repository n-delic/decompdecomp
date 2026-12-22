---
title: a goto into another arm's tail and a constant local give the constants the wrong saved registers
kind: function
compiler: KMC GCC 2.7.2 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 98-instruction N64 slot updater,
KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (`j; nop`, unfilled branch slots), with a loop that hoists the
stored constants 1 and 2 into `$s3` and `$s2`. The draft ended one arm with `goto block_9;` into the other arm's
two stores, and stored 2 from a local (`u8 two = 2;`), leaving `addiu $s3, $zero, 2` / `addiu $s2, $zero, 1`.

The source change, and the measured result before and after (scores, the judge used): write the two stores in both
arms with the literal 2 (jump2 merges the copies; 2 then has two references and ranks above 1), and put the two
address-taken results and their 8-byte hole in one `s32 ids[4]`. 254 -> 9 (tail copy with literal) -> 0 (stack
array), judged with fast_judge and saved by the app. Decomp-repair `goto_tail_copy_constant_local` (a rule) then
`stack_locals_one_array`; from the older saved best under `-g`: the rule, `narrow_widening`,
`counted_for_loop_frame`.

Failed experiments that would otherwise be repeated: each half alone is no better (tail copy keeping `two` 254,
literal keeping the `goto` 478); moving the `two = 2;` assignment into the arm gave 25 (registers only).
`goto_shared_tail` with `constant_local_restore` also reach 0, but only as a combined step.

What is controlled evidence and what is one function: the scores are one function.
