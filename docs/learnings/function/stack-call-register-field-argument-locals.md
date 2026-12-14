---
title: stack call register field argument locals
kind: function
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 205-instruction N64 status-line builder (SN64 GCC 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float
-mfp64`) whose `switch` has two arms calling `sprintf`-like `f(buf, fmt, R.m0, R.m4, R.m8)` (five arguments, the fifth
on the stack). Saved best 120: in both arms the format string's `lui $a1` came after the record's `lui/lw/addiu` base;
the target has it right after the base's `lui`. Arms with four arguments already matched.

The source change, and the measured result before and after (scores, the judge used):

`{ s32 a = R.m0, b = R.m4; f(buf, fmt, a, b, R.m8); }` in both arms: 120 -> 0 (app judge-worker, confirmed by
`compile_and_diff`). Staging all three fields: also 0. One arm only: 60. `b` alone: 40; `a` alone: 480.
decomp-repair `stack_call_register_arg_locals` (#3218) proposes it; its first child scores 0 from the saved best.

Failed experiments that would otherwise be repeated:

Staging only the stack argument (`c = R.m8`): 120. A `char *fmt` local: 120. `Rec *r = &R` in the block: 120.
`(&R.m0)[k]` and `s32 *r` spellings: 120. Other profiles (`-G8`, KMC 2.7.2) were far worse. prove_chain over all
families (400 children) found nothing.

What is controlled evidence and what is one function:

One function. Why the locals move the `lui` is a hypothesis (the first scheduler's dependence chains around the
stack-argument store), not read in sched.c.
