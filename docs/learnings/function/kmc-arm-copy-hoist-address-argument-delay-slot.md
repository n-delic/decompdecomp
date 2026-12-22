---
title: m2c's parameter copy in both arms is one copy above the if, and a call's address argument set before the test fills its delay slot (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 44-instruction N64 actor reset (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): if the actor has a name, look its
asset up with a five-argument call whose second argument is the actor's address plus 0xC and copy two halfwords of the
result; otherwise clear the fields; then a run of constant stores. The target copies the parameter into `$s0` in the
prologue (`sw $s0; move $s0, $a0; sw $ra`) and fills the name test's delay slot with the address argument
(`lw $v0, 0($s0); beqz $v0, ...; addiu $a1, $s0, 0xc`). m2c's draft copied the parameter into a local at the head of
each arm (`p = arg0;` twice) and wrote the argument as `p + 0xC` in the call.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (`fast_judge.py`, confirmed by `compile_and_diff`):
- m2c's draft (the saved best): 145.
- One pointer for the whole function (the copies merged, or hoisted as one `p = arg0;` above the `if`): 210. The prologue
  is right; the address argument is now scheduled after the stack argument's `li`, which fills the delay slot instead.
- The address alone staged in a local set before the `if` (copies kept in the arms): 190.
- Both: 0. Written by hand as `q = p + 0xC;` before the `if`, the call passing `q` (the else arm's `sh $zero, 0xC` as
  `*q = 0` is also exact).

decomp-repair rule `arm_copy_hoist_address_stage` (PR #4079) offers both edits as one child; judged 0 from the draft.

Failed experiments that would otherwise be repeated:

Every spelling of the call itself compiled identically (210): a full prototype, the actor as a typed record with
`&p->field`, a `(s16 *)((s8 *)p + 0xC)` cast, the address in a local declared inside the arm, the bank index or the
name in a local (190 for the name). Only a value computed before the branch moves the order. prove_chain (400 children
of the pinned library, all families) found nothing from the one-pointer source.

What is controlled evidence and what is one function:

One function. Why the in-arm address comes after the `li` is a hypothesis from the listings (the first scheduler's
order inside the arm, then reorg takes the arm's first insn for the slot), not traced in sched.c or reorg.c.
