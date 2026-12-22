---
title: a vehicle update under KMC GCC 2.7.2 -O2 (a sqrtf call's errno check ends its block, a vector's zero chain, m2c's reused names)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 216-instruction N64 vehicle update. Four wheel values (`p[0x630 + 4 * i] - 0.35f`) are
summed in a loop into a total and a front and a rear sum; when a per-vehicle flag is set, the halved front/rear difference
gives an angle (clamped, its sign from which side is larger), `sqrtf(1 - a * a)` rotates a 3x2 block of floats, and
the four values are nudged; then, if the total is positive, a quarter of it is taken off each value and pushed through
`multiplyVec3ByMat3` as the vector `{0, total, 0}`. The saved best was m2c's draft lightly edited: 1906.

The source change, and the measured result (the app's judge through `fast_judge.py`, then `compile_and_diff`):
- `c = sqrtf(t);` moved below the seven statements after it (none of which read `c` or `t`) to just before its use:
  1906 -> 951. GCC's builtin square root is `sqrt.s` plus an errno check (`c.eq.s; bc1t; jal sqrtf; mov.s`), and the
  check ends the basic block where the call is written. In the target the `sqrt.s` sits early (the scheduler moved it up
  within the block) but `c.eq.s`/`jal sqrtf` come after the nudges, so the call was written after them. Moving only the
  call line (leaving `t = 1.0f - a * a;` where it was) scores the same.
- m2c's `t = total * 0.25f; ...; v[0] = 0.0f; v[1] = t; v[2] = v[0];` as `total *= 0.25f;` and
  `v[0] = v[2] = 0.0f; v[1] = total;` with the sums initialised `total = front = rear = 0.0f;`: 951 -> 510 together
  (the vector alone 785). m2c writes `v[2] = v[0]` because one register is stored to both elements. The chain's order
  matters: `v[2] = v[0] = 0.0f` judged 2 on the matched source.
- m2c's one name `c` for a division and the square root split (a block-local `d` for the division): 510 -> 195.
- m2c's flag ladders (`f = 1; if (!(a > 0.0f)) f = 0; g = 1; if (!(b < a)) g = 0; if (f & g)`) as
  `if ((a > 0.0f) & (b < a)) { ... } else if ((b > 0.0f) & (a < b)) { ... }`: 195 -> 145.
- The two products `fs0 * p->k7C`, `fs0 * p->k94` written back into the front and rear sums (dead by then) instead of
  fresh locals: 145 -> 0. The target holds them in the sums' registers (`$f4`, `$f6`). With fresh locals the sums'
  global priorities also flip (the init chain's copies give the rear sum 16 references to the front's 14), which
  `fs1 = ft1 = ft0 = 0.0f` could fix alone (145 -> 80) but the reuse makes unnecessary.

Failed experiments that would otherwise be repeated: nine spellings of the products' update block (operand orders,
`t + t` against `2.0f * t`, one compound statement, a block of its own) all judged 80: the block's registers came from
the products being fresh locals, not from the spelling. `-O3` and `-O1` were further off (`plain_best.py` levels).

What is controlled evidence and what is one function: one function, each step judged by the app. From the saved best
a `prove_chain` run of the pinned library reached 1376-1421; from the state after the sqrt move and the vector chain,
existing families (`normalized_phase_split`, `guard_entry_init_sink`, `set_once_local_reuse`, `float_local_merge`,
`store_run_order`, `consumed_value_reuse`) reach 0 by themselves. The two missing steps are decomp-repair rules
`sqrt_call_sink_to_use` (new) and a third site of `store_then_chain_fold` (decomp-repair #4298): both together on the
saved best give 545, and the chain goes on to 0.
