---
title: A car force update typed from the target, a frame-held float as a record member, one local for two float constants and a delay-slot product (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
families: arm_shared_first_product_load, picked_value_accumulate_into_arms
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's per-frame car force update (351 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`): a
zeroing loop over four wheel vectors, four calls to a wheel transform (`func_800B8B30`, the last two with `0.0f` for the
angle), four calls to a 13-argument wheel force helper (the 13th, on the stack at `0x30($sp)`, always 1.0f from `$fs0`;
the helper's matched C takes 12, so the caller's prototype had 13), a damping of two wheel velocities, a lift force from
a state check, a sign branch (`-(p->f58 + 30.0f + p->f54 * h * h)` or not) and a scaled accumulate after an
if/else-if/else. The saved best was m2c's draft (6281 in the app, 6301 in the judge-worker).

The source change, and the measured result before and after (scores, the judge used):

The app's judge-worker (`fast_judge.py`), each step from the previous one; the last confirmed with `compile_and_diff` (0):
1. Written from the target with records (a car record of `V3`/`M3` members and arrays at the offsets the listing reads,
   a parameters record behind its first word) and plain statements, the 13-parameter prototype kept: 6301 -> 2513.
2. The value stored to `0x40($sp)` and reloaded after two joins, with no call in between and never address-taken, is a
   member of an aggregate local: `V3 v;` with the value as `v.z` gives the target's 0x88 frame (locals 0x38..0x4B, the
   spill at 0x4C): 2513 -> 2195. A plain `f32` stays in a register (frame 0x78).
3. `p->f54 * h` and the 30.0f set before the sign branch (`t = p->f54 * v.z; c = 30.0f;`): 2195 -> 625 (alone 1310 and 1320).
4. The k picked in three arms and used once after the join (`d += k * h;`) written as `d += (X) * h;` in each arm (jump2
   cross-jumps the tails back into one): 625 -> 560.
5. One `f32 c` for both constants: `c = 1.0f;` before the first helper call, the four calls pass `c`, `damp = c - x;`, and
   the later `c = 30.0f;`. One user variable is one pseudo: it crosses the calls into `$f20`, and the 30.0f web then shares
   it, as the target has. As two literals the 30.0f got `$f6`: 560 -> 220.
6. `t = p->f54;` (the load alone) before the branch and `t * h * h` in each arm: 220 -> 0. Both arms began with the same
   `mul.s`, and reorg moved one copy into the branch's delay slot and deleted the other, so m2c (and step 3) read the
   multiply as set before the branch.

Failed experiments that would otherwise be repeated:

For step 2: `v.x` and `v.y` 2205, `f32 hv[5]` as `hv[2]` 2223, `f32 pad[2]; V3 v;` 2223. For step 3: `c = 30.0f;` placed before
the lift check 925, at the function's top 1127. For step 5: `c = 1.0f;` at the function's top 300. A grid of the four statements
before the sign branch (24 orders, `v.z > 0.0f` or `0.0f < v.z`) compiled to identical instructions (220): the last reorder was
the delay-slot product of step 6, not statement order. Writing the k products in the other operand order changed nothing.

What is controlled evidence and what is one function:

One function. The step scores are controlled (one edit at a time from the previous state, the same judge). Steps 4 and 6 are
decomp-repair rules `picked_value_accumulate_into_arms` and `arm_shared_first_product_load` (decomp-repair #4648): from the
C before each step they give 625 -> 560 and 220 -> 0 (the child is the matched source); from m2c's draft
`arm_shared_first_product_load` gives 6301 -> 5941. Steps 2 and 5 need the target's frame offsets and its constants' registers:
repair requests 1797973093-5fcc and 1797973093-90cb.
