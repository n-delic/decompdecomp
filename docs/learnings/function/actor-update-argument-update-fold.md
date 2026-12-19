---
title: actor update argument update fold
kind: function
compiler: SN GCC 2.7.2 build 0001 (sn-n64-272-0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-19
---

What the function (or case) looked like and the exact compiler and flags:

A 978-instruction N64 actor update (SN GCC 2.7.2 build 0001, `-G0 -mips3 -O2 -mgas -meb -mhard-float`), held at 60
for over 270 minutes of earlier work. Its only difference was three instructions in the join block before a call to
a bearing function: the target sets `$a0` first (`move $a0,$s2; sra $s0,$s0,3; addu $s0,$v0,$s0; jal`), and every
source put the `move` after the arithmetic. The second argument was built in place:
`zDelta >>= 3; scaledZ += zDelta; zDelta = scaledZ; rawBearing = vecToAngle(temp_s2, zDelta);`.

The source change, and the measured result before and after (scores, the judge used):

Writing the argument as one fresh local, `s32 zSum = scaledZ + (zDelta >> 3);`, passing `zSum` and squaring `zSum`
after the call, took it from 60 to 0. `fast_judge` measured it and the app's `compile_and_diff` confirmed it. A
second spelling with two fresh locals (`zStep = zDelta >> 3; zSum = scaledZ + zStep;`) is also 0. decomp-repair
`argument_update_fold` makes the edit (its one child on the 60 source scores 0).

Why, read from GCC 2.7.2's `sched.c` (SN's copy) and the `-dS` trace:
- The first scheduler works backwards from the call. At that point its ready list held the `$a0` move (insn 934), the
  `addu` (927) and a USE, all at priority 1.
- `rank_for_schedule` breaks a tie by LUID, the insn emitted last first. `expand_call` emits the argument moves after
  computing the arguments, so the `$a0` move was picked first and placed after the `addu`.
- `adjust_priority` raises an insn that sets a live pseudo set exactly once to the maximum priority
  (`birthing_insn_p`). The in-place updates set `zDelta` several times, so they never got it. A fresh local and the
  shift's own temporary are each set once, so they outrank the `$a0` move, and the move lands before them, as in the
  target.

Failed experiments that would otherwise be repeated:

Folding only the sum (`zDelta >>= 3;` kept, then `zSum = scaledZ + zDelta`): 60. The shift's set is still multi-set
and ties with the move. Squaring through `zSum` itself (`zSum = zSum * zSum`), which makes it multi-set again: 60.
Copying the fresh local back to the old names before the call (`scaledZ = zArg; zDelta = zArg;`): 75. The earlier
notes list sign corrections, scoped helpers, shared Z snapshots and const callee pointers, all at 60 or worse. The
whole-library chain stopped at its 400-variant cap with 6,534 children unjudged, so the bounded search could not have
found this.

What is controlled evidence and what is one function:

One function. The scheduler rule is general GCC 2.7.2 behaviour, read from the source and seen in the trace. When
values computed just before a call are out of order with its argument moves, check whether they are sets of a
multi-set local.
