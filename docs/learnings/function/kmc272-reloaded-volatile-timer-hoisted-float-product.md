---
title: A global loaded twice in a row is volatile; a loop-invariant float product passed to a call is a local set before the loop; a converted global read into a temporary before a field store
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 127-instruction N64 frame-time update, the project's KMC GCC 2.7.2 profile, unchanged. On a first call (the actor
pointer above 100) it records the timer as a `u32`, resets an accumulator, sets three actor fields and refreshes the
actor; then every call takes `dt = timer - last` (`u32` to `f32`: `cvt.d.w`, the `+ 2^32` bias when negative,
`cvt.s.d`), stores `last = (u32) timer` (`bc1tl` with the `2^31` subtract in its delay slot), adds `dt` to the
accumulator and, for four entries of an `s32` index table, rotates each entry's matrix by `dt * 10.0f` and stores
`75.0f - acc * 30.0f` into it. The saved best (an m2c draft with search pins and a fence) was 1362 after 41 automatic
trials. The target loads the timer twice in a row (`lui; lwc1; lui; lwc1`), computes `dt * 10.0f` once before the loop
into `$f20` (`mov.s $f12, $f20` before each `jal`), and in the first block converts the timer, then stores the
halfword field, then the global.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`), then `compile_and_diff`:

| state | score |
| --- | --- |
| saved best | 1362 |
| typed rewrite: pointer parameter, `refreshActorDisplay(arg0)`, `u32` last time, `s32` table, record with a pointer | 1992 |
| + the timer `extern volatile f32` (rule `reloaded_extern_volatile`) | 1447 |
| + `rot = dt * 10.0f;` before the loop, `f(rot, ...)` in it (rule `loop_float_product_hoist`) | 480 |
| + the global's store written first in the first block (`store_run_move`, library) | 120 |
| + `now = timer; field = 60; last = now;` (the library's `byte_pointer_record_view` reaches 0 by another spelling) | 0 |

Without volatile, cse makes one load of the timer for both uses, and the two uses get one register. Without the local,
loop.c leaves `dt * 10.0f` in the call's delay slot: one more saved float register (`$f26`) and an 8-byte larger frame.

Failed experiments that would otherwise be repeated:

- All 120 orders of the first block's five statements (`grid.py`): best 120. The temporary is what moves the
  conversion ahead of the halfword store.
- From the saved best, folding m2c's two conversion expansions back into casts is worse alone (1382 -> 1822); with the
  volatile timer 1427, with the hoist 510, then the library drifts to 430. m2c copied the loop's `var_s1 = 0;` into both
  arms of the `2^31` test, which hides the conversion from the unsigned conversion families (rule
  `arm_identical_tail_sink` sinks it), and `unsigned_double_bias_fold` gives no child inside the search's
  `do { if (...)` fence. Both are on the repair list (1797927735-0bb6).
- prove_chain from the typed volatile source before the rules: 1447 -> 1217 -> 947, then none of 214 children better.

What is controlled evidence and what is one function:

Each row is one edit on the row above, judged exactly; the three rules' children reproduce the rows they name
(decomp-repair #4262). That the timer was declared volatile is read from the target's double load; that it is a timer
updated elsewhere is one function's reading.
