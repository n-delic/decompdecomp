---
title: A set-once record pointer's birthing boost decides which float temporary local-alloc gives $f2
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
A 746-instruction N64 steering routine (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`) opens with three float copies from a
path record into a never-read stack array, then a difference against the racer's position and a matrix call:

    rec = &gPath[idx];
    self = &gStates[idx];                 /* idx * 0x8B4: nine shift/add insns */
    target[0] = rec->dir[0]; target[1] = rec->dir[1]; target[2] = rec->dir[2];
    diff[0] = target[0] - self->pos[0]; diff[1] = ...; diff[2] = ...;
    mulMat3Vec3(diff, local, self->rot);

At 60 the only differing rows were the three temporaries' registers: ours `$f2, $f4, $f6` for `target[0..2]`, the target's
`$f4, $f6, $f2`. Statement orders, alias spellings (struct members, `*(f32 *)((u8 *)p + K)`), scalar copies and `volatile`
all stayed at 60 or got worse.

The cause, from `passes.py --sched-verbose` and the `.lreg` dump:
- The three temporaries are block-local, so local-alloc (`local-alloc.c`, `qty_compare_1`) gives registers in order of
  `floor_log2(refs) * refs / (death - birth)`: the shortest-lived first, and it takes `$f2` (`$f0` holds the position loads).
  Ours lived 17, 18 and 19 insns; the target's order means `target[2]` lived shortest, i.e. its load came after the index
  calculation in the first scheduler's output.
- sched1 (`sched.c`, `adjust_priority`) raises any insn that sets a register set only once (`birthing_insn_p`:
  `reg_n_sets == 1`) to the maximum priority. `self = ...` was such an insn, so in the backward pass it beat the `target[2]`
  store (priority 7) and the whole index calculation was placed after `target[2]`'s load and store.
- The target reuses `$s0` for `self` and for the loop's `other = &gStates[slot]`: one variable, set twice, so not birthing.
  With that, the store goes first; the `target[2]` load and the calculation insns then tie at the boosted priority and
  `rank_for_schedule` falls back to `INSN_LUID`: the later source statement is placed later. So `self =` has to be written
  before the `target[2]` line too.

The source change, and the measured result before and after (scores, the judge used):
`fast_judge.py` (the app's judge), confirmed by the app:
- one pointer variable for `self` and the loop's `other` (two sets): 60 (sched1 now places the store after the calculation,
  the load still before it);
- `self =` above the `target[2]` line alone: 60 (sched1 hoists the load back above the birthing calculation);
- both: 0.
The library reaches it from the 60 source: `store_run_move` (`target[2]` after `self`) and `pointer_local_reuse` merged as one
child (`prove_chain.py --families pointer_local_reuse,...,store_run_move --combine 10`: 60 -> 42 -> 0).

Failed experiments that would otherwise be repeated:
- All 36 orders of the three copies and the three differences: best 42 (copies 0,2,1), none 0.
- `-fno-schedule-insns` as a profile trial: 6167; SN 2.7.2 drivers: 17605.
- Interleavings of copies and differences, `diff` read back from `rec->dir`: 460 to 3770.

What is controlled evidence and what is one function:
The priority values (`7f000001` for birthing insns, 7 for the store) and the local-alloc lifetimes (17/18/19 insns, then
16/17/21 with copies 0,2,1) are read from this function's dumps; the match is one function. Related: the same boost on a
loaded pointer (`shared-deref-pointer-local-birthing-sched.md`) and on store order (`sched1-birthing-priority-and-store-order.md`).
