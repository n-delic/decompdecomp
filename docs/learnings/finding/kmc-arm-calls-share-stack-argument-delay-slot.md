---
title: A stack-argument store in an arm branch's delay slot that neither arm keeps: both arm calls passed it (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 asset-lookup loop of 63 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. Each record picks one of two
lookups in an `if`/`else`; both are unprototyped (`void *f();`) and take the same four leading arguments
(`*(s32 *)p, &buf, 0, (s8)(gBankIndex - 1)`). The m2c draft passed a fifth argument, `1`, to the first call only (the
target's `sw $s2, 0x10($sp)` with `$s2 = 1` hoisted out of the loop). The target:

```
slti  $v0, $v0, 0xA
bnez  $v0, .Lelse
sw    $s2, 0x10($sp)        <- the 5th argument, in the delay slot
lw    $a0, 0x0($s0)         <- then arm: no store of its own
...
.Lelse:
lw    $a0, 0x0($s0)         <- else arm: no store either
```

Ours (160, every other row right) had `addiu $a1, $sp, 0x18` in the slot and the store at the head of the then arm.

The source change, and the measured result before and after (scores, the judge used):

Give the second call the same trailing argument: `func_800CA3F8(*(s32 *)p, &buf, 0, (s8)(gBankIndex - 1), 1);`.
160 -> 0 in the app's judge, with no other change. reorg fills the conditional branch's slot from the arm it jumps to
(own thread) and deletes the identical first insn of the fall-through arm (hypothesis from the dbr dump, not read in
reorg.c: with one call passing the argument, the `.dbr` dump shows `addiu $a1` taken from the else arm and the
fall-through's copy gone). A store that only one arm makes is never that common first insn, so the slot takes the next
insn the arms share. A stack-argument store in the slot that no arm keeps therefore means every arm's call passed it.

decomp-repair rule `arm_call_stack_argument_share` (RetroReversing/decomp-repair#4091) writes it: two calls in the arms
of an `if`/`else` with the same leading arguments, one with a trailing argument more, guarded on the target's branch
followed by `sw $..., 0x10($sp)`.

Failed experiments that would otherwise be repeated:

- The library before the rule (110 children of decomp-repair main 694d8f0, and 400 judged children of the pinned
  release through `prove_chain.py --families all`) had no child adding the argument; `callee_arity_trim` and
  `signatures.py` suggest the opposite (dropping the `1` from the first call because the callee's matched C takes four
  parameters). The target's store proves the extra argument is passed; follow it, not the callee's definition.

What is controlled evidence and what is one function:

One function, but a controlled single edit (only the argument added, 160 -> 0). The reorg explanation is a hypothesis
from the dumps.
