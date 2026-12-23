---
title: A float solver's prologue order and registers come from reused variables and a dead parameter (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 487-instruction float friction solver of a racing game (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`):
a clamp of one float parameter, a prologue block computing a ratio, a stiffness product, a force
`k * dt / (k + 1.0f / x)` and a limit, then two early branches with `sqrtf` lengths, a four-way
split, a `safeDivideF32` call and four more arms that update a record and a status byte. m2c's draft
was a goto graph (18655). After a typed rewrite only the prologue's register numbers and its
schedule differed, and they cascaded through every later block.

The source change, and the measured result before and after (scores, the judge used):

App judge (`fast_judge.py`, confirmed with `compile_and_diff`):

1. Typed records and per-arm tails: m2c's joins (`goto block_58` to one `x48 += w * k` at the end) were
   one copy of the update and a `return` in every arm; GCC's cross-jumping merged them into the last
   copy, which is why the target's returning arms sit after it (18655 -> 6945 typed, -> 2480 per arm).
2. Library splits (`m2c_value_temporaries_readback`, `local_split_new`, `self_update_local_split`,
   `commute_factor`, ...) took it to 880 with only the prologue left.
3. The reads before the status-byte store: the target loads `car->x614` and `t->x0` before `sb $zero`
   and reloads `t->x0` after it, so both reads are statements before `t->x58 = 0;`, x614 first (45 -> 25).
4. **One variable for several disjoint values** made the pseudo multi-block (global) and raised its
   global-alloc priority (floor_log2(refs)*refs/live): `limit = car->x614; ... k = limit * t->x0;
   limit = k * dt; force = limit / (k + 1.0f / t->x14); limit = maxF * stiff;`, with the early
   branches' `sqrtf` lengths also written as `limit` (1070 -> 705, then 130 -> 45 with the next).
   The shared pseudo's output and anti dependences also gave sched1 the target's order.
5. `stiff` (the first `t->x0` read) reused for a later arm's `e = -vel->x`: a block-local `stiff` takes
   `$f4` in local-alloc before global-alloc can give it to `limit`; as a global it loses to `limit`.
   No gain alone, -85 together with the length merge.
6. **The force written into the dead float parameter** after its copy (`dt = timeStep; ...
   timeStep = limit / (k + 1.0f / t->x14);`): the target receives `dt` in `$f12` and copies it out
   only after `k`; one pseudo for both values conflicts with `k` (`$f8`) and `ratio` (`$f10`), so the
   force gets `$f12` (25 -> 0). The copy `dt = timeStep;` placed after `k` was needed on its own
   earlier (2480 -> 2085).

Failed experiments that would otherwise be repeated:

- Statement order of the prologue (20 orders) and declaration order (moving each local first or last):
  no change at all; sched1 and the allocator ignore both here.
- A separate local for `car->x614` / `k * dt` and its own `limit`: 945 (the schedule breaks).
- `-limit` written in place in the second branch scored lower (900) but is wrong C: the shared code
  after that branch's non-returning arm compares against the original `limit`. Use a new local there.

What is controlled evidence and what is one function:

One function, matched (`verified`). The allocation reasons (block-local pseudos tie and allocate in
local-alloc before global-alloc; a pseudo live in two blocks is global; global order is by
refs/live priority) are GCC 2.7.2's `local-alloc.c`/`global.c` and were checked against `passes.py`
dumps of each step. Repair list: 1798025683-3121 (dead parameter reuse), 1798025683-12af (paired
disjoint float merges), 1798025730-beca (goto-end tail per arm).
