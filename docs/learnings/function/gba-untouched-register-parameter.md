---
title: a void tail call whose target never loads r0 passes the caller's own parameter (GBA, old_agbcc, 15 -> 0)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

A 10-instruction Thumb function of a GBA game that stores zero to a fixed RAM word and calls one callee
(`push {lr}; ldr r2, =ADDR; movs r1, #0; str r1, [r2]; bl callee; pop {r0}; bx r0`). m2c drafted
`void f(void) { *(s32 *)ADDR = 0; callee(); }`. Saved best 15 (an earlier agent's too): the store used r1 for the
address and r0 for the zero, where the target uses r2 and r1. Pointer locals, zero locals and their orders all stayed
at 15.

Source change: `void f(s32 arg0)` and `callee(arg0);`. No instruction loads r0 before the `bl`, so m2c sees no
argument, but r0 still holds the caller's first argument at the call. Once it is live up to there the compiler cannot
use it as a scratch register, and the two scratch registers move up by one. Measured 15 -> 0, accepted by the app's
judge with the function's own profile.

What the library lacked: `prove_chain.py --families all` found nothing from the saved best (14 children, none under
15). `arm_moved_param_argument` needs a move into the argument register, and the passthrough families read MIPS only.
decomp-repair `arm_untouched_param_argument` (RetroReversing/decomp-repair#2552) follows the target's assembly over
its branches, finds the argument registers that still hold their entry values at each call, widens the signature and
passes them on. From the saved best it offers one child, which is the matching source (standalone judge 15 -> 0).

What to read in a diff: every register one above the candidate's in a small Thumb function with a call, and r0 (or the
lowest free argument register) never written before the `bl`.

Controlled evidence is this one function; the rule that a register live to the call is unavailable as a scratch
register is general, but which register the compiler picks next is a hypothesis outside this shape.
