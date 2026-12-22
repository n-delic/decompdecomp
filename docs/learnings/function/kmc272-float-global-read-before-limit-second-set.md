---
title: A float global loaded before a limit's constant is a local set twice (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 376-instruction N64 game-state `switch` (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`). One arm picks a frame-time
limit by TV type and compares it with a float global:

```
lw    $v0, %lo(osTvType)($v0)
lwc1  $fv1, %lo(gGameTime)($at)     # the global first
lui   $at, 0x3da3 ; ori ; mtc1 $at, $fv0   # 0.08f
beqz  $v0, L
nop                                 # empty delay slot
lui   $at, 0x3d88 ; ori ; mtc1 $at, $fv0   # 1/15
nop
L: c.lt.s $fv0, $fv1 ; bc1t <end of the switch>
```

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed by `compile_and_diff`), 540 -> 0:

1. 540 -> 535: the saved best had the compare backwards (`if (!(lim > G)) { S } } else { S }`). The target's `bc1t`
   goes to the code after the `switch`, so the source is `if (lim < G) break;` with `S` once after the `if`. This
   corrected a wrong saved best (a behaviour change), so it is not a permuter rewrite.
2. 535 -> 370: `G` read into a fresh local before the limit's sets (`now = G; lim = 0.08f; if (tv) lim = 1/15; if (lim <
   now)`). The registers are right, but the load still sits in the branch's delay slot, after the constant.
3. 370 -> 0: that local given a second set at an earlier float-literal compare in the same arm,
   `getTimeSinceMark() > (now = 4.0f)`.

Why (gcc-2.7.2 `sched.c`): `adjust_priority` gives an insn the block's top priority when `birthing_insn_p` holds, i.e.
its destination pseudo has `reg_n_sets == 1`. The first scheduler works backwards, so the boosted load of `G` is placed
last, right before the branch, and reorg moves it into the slot. A second set takes the boost away, and the tie with the
constant is broken by insn order (`rank_for_schedule`: LUID), which keeps the order the source gives. `reg_n_sets` is
counted by `flow.c` on the insns that survive it, and `combine.c` decrements it for the sets it folds. So the second set
must survive both passes: a copy of a call result (`now = getTimeSinceMark()`) is folded and does not count; the constant
set the compare reads does. The target already holds that 4.0f in `$f2`, the register the time value takes, so the
extra set costs no instructions.

decomp-repair rule `float_global_compare_read_second_set` (#4194) writes steps 2 and 3 as one child.

Failed experiments that would otherwise be repeated:

- The limit as `if/else` or a ternary, the read before or after the limit's first set: 370-755.
- `*(volatile f32 *)&G`: 1040 (a volatile load can't move, and scores worse).
- A second set from a dead initialiser (`f32 now = 0.0f;`), a call result (`now = getTimeSinceMark()`), or a case-9
  value (`now = randomFloat(3.0f)`, `= func()`): cse, flow or combine removes them, so the load is still boosted (370/525).
- Reusing the local in another arm that reads the same global (`now = G; gMenuTimerStart = now;`): the order is right,
  but that arm then shares the local's register (20; 10 with case 9's countdown value in the limit's variable). The
  target has `$f0` there and `$f2` here, so they were different variables.

What is controlled evidence and what is one function:

One function. The sched.c reading (birthing boost, `reg_n_sets` after flow and combine) was checked in the
`passes.py --sched-verbose` notes: the load's `7f000001` priority goes away once the set survives combine.
