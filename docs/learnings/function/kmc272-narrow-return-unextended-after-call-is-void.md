---
title: A narrow return the target never extends after its last call is void (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
families: narrow_return_unextended_void
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu save-slot opener (63 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`): it reads a slot's
status, does a discarded volatile read of a pad word (`lhu $v0, 0($v0)` in the guard's delay slot), and when the
status is set clears it, stores a few globals and calls a menu routine with an argument a `switch` on the status picks.
The saved best declared the function `u16`, kept the volatile read in a result local (`ret = *(volatile u16 *)&G;`),
assigned the call's result to it (`ret = f(a);`) and ended `return ret;`. Its callers drop the result.

The source change, and the measured result before and after (scores, the judge used):

`u16 func(...)` written `void func(...)` and `return ret;` written `return;` (the dead assignments may stay): 400 -> 0
in `fast_judge.py` and in the app's `compile_and_diff`. The 400 was two rows: an extra `andi $v0, $v0, 0xffff`
before `jr $ra` (GCC re-extends a narrow result after the call), and the switch's default arm, `li $a0, 0xE`, put in
a `beql`'s slot instead of a plain `beqz` falling to its own label (a live `$v0` at the exit changes reorg's choice).
Both go with `void`. The clue in the target: after the last `jal` nothing writes `$v0` before `jr $ra`.

decomp-repair rule `narrow_return_unextended_void` (PR RetroReversing/decomp-repair#4148) proposes this as one child.

Failed experiments that would otherwise be repeated:

None by hand. `dead_v0_void_return`, `discarded_result_void` and `void_callee_nonvoid_return` give no child on this
shape (decomprepair 0.6.1127): the first only reads its two delay-slot shapes.

What is controlled evidence and what is one function:

One function. The rule's guard was checked against the same C with an `andi $v0, $v0, 0xFFFF` added after the target's
`jal` (no child), and on the already-`void` source (no child).
