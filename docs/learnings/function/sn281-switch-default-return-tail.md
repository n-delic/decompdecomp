---
title: a switch's default return and its end return swapped (SN 2.8.1 cross-jumped case tails), and a zero-argument call through a field
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function looked like: a 51-instruction N64 event handler (a bowling game) switching on an event code: one case
tests a field and a global, then calls a callback read from the object (`*(s32 (**)(void))(obj + 0x38)`) and, if it
is absent or returns nonzero, makes two calls; two other cases make one call each; unknown codes return 1, the rest 0.

The source changes and measurements (`fast_judge`, the app's judge-worker; the app recorded 0):
1. The callback call `fn(D_8008C8C4)` became `fn()` with the pointer typed `s32 (*)(void)`: 310 -> 210. The target's
   `jalr` window sets no argument register; the `lui $a0, %hi(D_8008C8C4)` before it sits in the guard branch's delay
   slot and is half of the next call's argument, hoisted by the scheduler. m2c counted it as an argument.
2. m2c's `switch { ...; break; ... default: return 1; } return 0;` written as each case returning 0 and
   `return 1;` after the switch (no `default:`): 210 -> 10. With `break`, every case jumps to the one block after the
   switch and jump.c's cross-jumping merges the cases' `return 0` tails onto it, so the callback's failure branch went
   straight to the epilogue with `move $v0, $zero` stolen into its delay slot. With per-case returns the failure branch
   shares the next case's `v0 = 0; j epilogue` tail and reorg fills its slot from the fall-through (`lui $a0`).
3. The first case's inner `return 0;` after its two calls removed, so the success path falls out of the `if`s to the
   case's own `return 0;`: 10 -> 0. Without it the failure branch shared the success path's tail (`beqz` to +0x98
   instead of +0xa8).
Steps 2 and 3 only pay off together: 3 alone from the step-1 source is 210, the same as before.

Library: decomp-repair `indirect_call_arity` now drops every argument of an indirect call whose window sets no
argument register (it required at least one before), unless the branch that opened the window set one in its delay slot
with a whole value; `switch_default_return_tail` (new) emits step 2 and, as one combined child, steps 2 and 3. From
the saved best the chain is `indirect_call_arity` (210) then `switch_default_return_tail`'s combined child (0).

Failed experiments that would otherwise be repeated: all 24 orders of the four arms with `break`s (best 110 before
step 1); `if (fn != NULL && fn() == 0) break;` and goto-shared returns (110); a single `ret` variable (1349); the
`shared_return` family's goto form (10, stuck on the same branch target). KMC GCC 2.7.2 (420) and SN 2.7.2 (740) are
far worse: the saved SN 2.8.1 profile is right.

What is controlled evidence and what is one function: one function. The cross-jumping reading is from the `.jump`,
`.jump2` and `.dbr` dumps of the step-1 source (`passes.py --save`) and `reorg.c` (`mostly_true_jump`,
`fill_eager_delay_slots`), not from a controlled sweep.
