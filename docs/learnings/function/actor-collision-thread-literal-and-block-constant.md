---
title: An actor-collision thread 12504 -> 0: frame layout from the target, a block constant local, and a float literal loop.c must hoist
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 435-instruction N64 thread (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, the function's own profile, unchanged):
an endless `for (;;)` that waits a frame, copies four actors' velocity vectors into a frame array, marks which pairs of
actors overlap (a 4x4 byte matrix), merges the marks transitively, then pushes each overlapping group apart by a
fixed step (12.8f) until no pair overlaps and shares the group's velocities out. Saved best 12504 after earlier agents.

The source change, and the measured result before and after (scores, the judge used):

Every score is `fast_judge.py` (the app's judge), confirmed with `setup.py try`.

1. A record pad one word short (`pad8[0x5C]` put a field at 0x64 where every target load reads 0x68): 12504 -> 9231,
   together with the direction vector's indices (`dir[1] = 0`, x in `dir[0]`, z in `dir[2]`, read from the stores at
   0xC8/0xCC/0xD0).
2. The velocity copy as a struct copy (`vel[i] = a->vel;`, the target's `lw/lw/lw/sw/sw/sw`) and the three vectors as
   `f32 [4]` (each 16 bytes apart in the frame): 9231 -> 7842.
3. Float reciprocals computed together right after the count (`inv = 1.0f / n; inv2 = 1.0f / (n + 1);`): the shorter
   life of `1.0f` keeps loop.c from hoisting it (`threshold * savings * lifetime < insn_count`), so it is loaded in the
   loop as the target does: 8708 -> 7960 (with step 4's user local still in place).
4. Separate frame arrays instead of an all-locals struct: 7960 -> 5347.
5. `0x13` stored through one local (`b->m1EC->mC = ctl->mC = mode;`): 5347 -> 5050; the same actor variable `a` reused
   in the last loop (the target has it in `$s4` there: `a` is dead after the push loop, and the extra references raise
   its priority over the counter): 4650; the callee's float prototype (`setSfxVolumeByDistance(s32, void *, f32, f32)`
   with `256.0f, 5120.0f`): 4379; the overlap re-test reading `b = gLinkedActors[j];` into the saved local before the
   call: 3884; `dir[0]` computed before `dir[1] = 0`: 3824.
6. `mode = 0x13;` as the first statement of the `if (flags[i][j])` block that stores it: a user variable set and used in
   one basic block is movable out of the inner loop (loop.c `reg_in_basic_block_p`), but in the outer loop its set is
   after a jump (`maybe_never`) and it is a user variable, so it stays at the inner loop's preheader in `$s7`, as the
   target has it: 3764 (the frame and every register right).
7. The step written as the literal `12.8f` at its two uses instead of a `step` local set before the `for (;;)`: loop.c
   then hoists the literal out of the inner loops itself, the moves lower its `threshold` (`threshold -= 3` per move) and
   the frame address of the velocity array stays at the fourth loop's preheader instead of before the `for (;;)`:
   3764 -> 0. Step 6's local was not needed once 7 was in (the chained literal store also matches).

The library family `preheader_local_inline` already writes such a literal back, but it declined on the saved best because
the body held `#define cx c[0]` / `#define cz c[2]` beside its locals (it used `view`, which declines on any directive).
decomp-repair now runs it through `view_with_defines` (it leaves a local a macro reads alone).

Failed experiments that would otherwise be repeated:

- A struct around all the frame arrays (to share the `sp+0x18` base the loops use): worse (5347 without it).
- A goto outer loop (to stop loop.c hoisting out of it): 5888, every hoisted frame address then sits in the loops.
- `u8 *pb = buf; u32 *pe = &e1;` user locals before the loop: 4226-4426.
- A block-scoped `V3 *pv = vel;` before the fourth loop: the address lands where the target has it, but the push loop's
  address becomes one reduced pointer (`pv` is invariant there) instead of base + stepped offset: 3705, then no further.
- `mode = 0x13;` before the push loop (outside the block): the `li` fills the entry test's delay slot (3824).

What is controlled evidence and what is one function:

One function. The loop.c reasons are read from loop.c (`scan_loop`'s three movable cases and `move_movables`'s
threshold) and the `.loop` dumps of each candidate (`passes.py --save`), not from a controlled program.
