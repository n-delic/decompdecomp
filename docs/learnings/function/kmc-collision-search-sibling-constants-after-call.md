---
title: a collision search's sibling from its matched twin: the float constants set after the run-list call, the negation inline (KMC GCC 2.7.2, 2785 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 217-instruction N64 collision search, the sibling of the one in
`kmc-collision-search-halfword-copies-and-for-loop-frame-slot.md` (same unit, same quad-tree lookup, run-list expansion
into a `u16` stack array, 5/6 range test, 7|9 test and ray test). It differs in three places: the node pool is a global,
the run list's last argument is `-1`, and it keeps two floats across the loop. One is the nearest absolute distance
(`$f20`), the other the signed distance of that hit (`$f22`). After the loop it normalizes the 3x3 matrix's three rows
when the hit's flag `0x1000` is set, then moves the point back along the second row by the signed distance and returns
the hit's record. Frame 0xF8, s0-s7, fp and f20/f22 saved, one spill (the sub-index, `0xB6($sp)`).
gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile; no profile change.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`setup.py try`) and `fast_judge.py`. The saved best was m2c's draft (2785).
- Rewritten from the matched twin's C: typed `f32 *` parameters, `f32 sp20[10]` and `u16 sp58[36]`, both floor
  conversions inline as `(s16)` ternaries, a `u16` count, the `u16` kind copy before the 5/6 test, a plain `for` loop,
  an `s16` ray-test result and the distance read once into a local (`d = spA4; a = fabsf(d); if (a < best) { best = a;
  ...; signedBest = d; ...}`): 2785 -> 300 at the first compile. Only `$f2`/`$f4` exchanges and the place of the
  `250.0f` setup were left.
- m2c's `t = -signedBest;` and three `row[k] * t` products as `row[k] * -signedBest` three times: 300 -> 240 (the
  negation's register then follows the products', `$f2`, not `$f4`). The library's `arm_private_rename` reaches the
  same 240.
- `signedBest = 250.0f; best = 250.0f;` written after the `splitRunTableByValue(...)` call instead of before the table
  read: 240 -> 0. Both floats live in callee-saved registers (`$f22`, `$f20`), so the scheduler moves their `lui`/`mtc1`
  up past the call into its argument setup either way. The written position only sets their order among the setup
  instructions: written before the table read they come first, ahead of `li $a3, -1`; written after the call they come
  after the `lw` of the table base, as in the target. The same assignments folded into the `for` header also give 0. The
  library's `statement_slide` reaches 0 in two moves (240 -> 180 -> 0).

Each piece of the match reverted alone to m2c's spelling, and whether the library (pin v0.6.716 modules, decomp-repair
main's rules) brings it back to 0:
- the floor conversions m2c's way (an if/else into a temporary, `<< 0x10` / `>> 0x10`): 585, the library stalls at 410
  (repair request bbaf, filed from the twin);
- the guarded do-while: 756 -> 0 (`counted_for_loop`);
- the 5/6 test as `(u32) (k - 5) >= 2U` with an `s32` masked copy inside: 490 -> 0 (rule
  `halfword_copy_before_range_test`);
- the count `u8` with its `& 0xFFFF` copy: 150 -> 0 (rule `byte_local_halfword_mask_u16`);
- the distance read twice (`fabsf(spA4)`, `signedBest = spA4`): 215 -> 0 (`independent_statement_swap`);
- the run list as m2c's one-word `s32 sp58` (frame 0xB0): 186 -> 0 (`stack_object_extent`);
- `char sp20[0x28]`, `void *` parameters, or the ray test's result as `s32 << 0x10`: 0, no effect.
From the saved best, `prove_chain --families all --max-judged 0` stalls at 1284 (volatile_access_pin, assignment_use_sink,
loop_step_slide, skip_join_loop_wrapper, narrow_widening, source_variable_reuse, entry_parameter_copy,
statement_group_order). The floor conversions (bbaf) are what it lacks.

Failed experiments that would otherwise be repeated:

Moving the `250.0f` assignments anywhere before the call (above the table read, after the count's load, `best =
signedBest`, chained `a = b = 250.0f`, the counter's start between them) changes nothing (240). Either one at the top of
the function: 875 to 905. The signed distance's own temporary for the negation (`t = -signedBest` in the read-once
local's name) or the loop's two float locals exchanged: 275 to 300.

What is controlled evidence and what is one function:

One function. Each reversion above was measured alone against the matched source, and its library run started from
that reversion. The twin's matched C was the starting point. A sibling in a unit that has a matched twin should start
from the twin's C, not from its own saved best.
