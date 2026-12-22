---
title: A varargs walk's value is read in the loop, not after it (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 29-instruction N64 actor setter in a racing game, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It stores its
second argument on the actor, walks its variadic list with an `s16` counter until the counter passes that argument
or the count, and passes the last value read to the asset setter (`setActorAsset(actor, name, 0)`). The target
loads the value inside the loop (`and; addiu $t0, $v1, 4; ...; lw $v1, 0($v1)` before the counter's tests) and
copies it to `$a1` in the exit branch's `bnel` slot. m2c's draft read it once after the loop and doubled the
call's first argument from that slot copy: `setActorAsset(arg0, arg0, *(s32 *)temp_v1, 0);`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge worker (`fast_judge.py`) and the app's `compile_and_diff`:
- m2c saved best: 720.
- the call's arguments fixed alone (`setActorAsset(arg0, *(s32 *)temp_v1, 0)`): 810.
- the read moved into the loop alone (`name = *(s32 *)temp_v1;` after the cursor step, the 4-argument call kept): 840.
- both: 0. A plain rewrite with `__builtin_next_arg` and the va_arg expression
  `ap = (char *)((((s32)ap + 3) & -4) + 4); name = ((s32 *)ap)[-1];` in a `do { } while (i <= index && i < count);`
  was also exact at the first compile.

decomp-repair rule `va_arg_loop_value_read` (RetroReversing/decomp-repair#4211) writes both edits as one child from
the saved best (720 -> 0) and from the call-fixed state (810 -> 0).

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` on the saved best under library 0.6.716: nothing improves on 720 in 400 judged
children. `target_call_arity` drops the trailing `0` (the wrong argument); `passthrough_argument` adds arguments.

What is controlled evidence and what is one function:

One function. The two-edit interaction (each worse alone) is measured; that GCC keeps a va_arg read in the loop
rather than sinking it is the plain reading of the source and was not traced in the compiler's passes.
