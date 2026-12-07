---
title: condition assign reread scheduler load order
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags: a 354-instruction N64 movement handler,
gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g. A two-arm test `(turn > 0 && anim != t[14]) || (turn < 0 && anim != t[15])`
whose body calls `setActorAnimation(a, t[k] & 0xFFFF, 0)`. The target loads `a->anim` (`lh`) before the table word (`lw`).

The source change, and the measured result before and after (scores, the judge used): m2c's `x = t[14]` held in a local
assigned in the condition (`a->anim != (x = t[14])`, body reads `x`) gave 120 (only the lh/lw order differed): sched1 hoists
the load whose value lives on to the call. Writing the read itself in the condition and in the body
(`a->anim != t[14]` ... `t[14] & 0xFFFF`, cse reuses one load) gave 0. Before that, `or_arm_split` (the `||` as two
`if`/`else if` arms with the call twice) took 325 -> 120. fast_judge, then compiler_experiments with -g.

Failed experiments that would otherwise be repeated: operand order `(x = t[14]) != a->anim` (130), casts on `a->anim`
(120), the `||` form with the local (325), a nested `if (turn>0) { x = ..; if (..) }` (575).

What is controlled evidence and what is one function: one function. Family: decomp-repair `condition_assign_reread`.
