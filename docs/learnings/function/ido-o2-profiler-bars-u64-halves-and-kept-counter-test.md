---
title: IDO -O2 profiler bars, u64 halves rejoined, a row index local, and a counter's constant start value still tested
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 281-instruction N64 debug drawer (IDO 5.3; the project's default profile is `-O1 -mips1`) that walks a task list twice: once
for the smallest 64-bit start time, once to draw a bar for each task, its width and place computed from `u64` times. Best 9714
under `-O2 -mips2`, m2c's draft unchanged, after a dozen sessions that never compiled one. `ldc1`/`sdc1`, `bnel` and filled
delay slots give the profile.

The source change, and the measured result before and after (scores, the judge used):

A typed rewrite from the target's assembly (`fast_judge.py`; then `suggest` with the profile, saved for this function only):

- records with `u64 start, end`, `diff * 64 / 3000`, `(f32) diff`, `u32` parameters for the float arguments, one pointer to the
  current row (`time = &task->times[task->index]`): 4637;
- the index in an `s32` local and the row subscripted at every use (`task->times[idx].start`; the byte in `$v0`, base first in
  the `addu`, no `addiu 0x40`), and `x = 0.0f;` after the width: 124;
- the second double constant one bit lower (`64 * 60 * 0.000001`, not `60.0 / 1000000.0 * 64.0`) and two unused words: 100;
- the second loop's test `(y & 0xFFFFFFFF)` for `y != 0`: 0.

The last row was one missing `beqz $s2` at the second loop's entry. `y = 0xD9` is set before the first loop, so uopt knows its
value and drops the test from the entry; the target keeps it. The mask leaves no instruction and stops the fold. `(y | 0)` does
the same. Which form the original had is not known: the match relies on this no-op.

From m2c's draft, by edits the library now has: 9714 -> 5512 (`m2c_u64_record_halves_rejoined`) -> 1392
(`float_argument_unsigned_conversion`) -> 547 (`goto_walk_saved_floats_do_while` with `double_literal_global`) -> 309
(`byte_index_row_pointer_local`) -> 84 (`call_result_one_local`) -> 24 (`allocation_lever`) -> 6 (`m2c_unread_scalars_drop_all`
with `frame_copy_local_fold`) -> 0 with the double literals written in place of their two `f64` locals. The new rules are
decomp-repair #4439, with `conversion_result_before_zero_store` and `counter_start_test_kept_by_mask` (100 -> 0); the `f64`
literal step is on the repair list (`loop_float_literal_inline` takes no `f64` local).

Failed experiments that would otherwise be repeated:

- For the entry test (100 each unless noted): `y` as `u32` or a pointer, `y > 0` on a `u32`, `0 < y`, plain `y`, `!(y == 0)`,
  `y - 0`, `while` and a guarded `do`, `y` copied from another local, `y = 0xD9` again inside the first loop; `y > 0` on an
  `s32` 300, a compare with a local that holds 0 458, `y = 0xD9` between the loops 310, a `break` in the body 760.
- `-O3 -mips1`, which the notes proposed because the neighbours use it: 29965.
- The goto walk rewritten before the double literals: 1392 -> 1797, worse alone.

What is controlled evidence and what is one function:

One function; the scores are single edits under one profile. That uopt propagates the constant into the entry test is read from the
twenty spellings, not from its source (IDO has none here): a hypothesis.
