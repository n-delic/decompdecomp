---
title: Out-parameter weights read in a lerp loop are register copies made before it; the counter start scoped at the run's head (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 77-instruction N64 keyframe interpolator (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It calls a matched segment
finder that fills `&index, &w0, &w1`, lerps three floats `out[k] = w0 * a[k] + w1 * b[k]` over two vector rows of a
track record, then does the same lookup for a quaternion pair and builds a matrix. The target loads both weights
(`lwc1 $ft1, 0x2C($sp)`, `lwc1 $ft0, 0x30($sp)`) once, right after the `jal`, with `move $a2, $zero` (the counter) in
front of the index load; the loop holds only the two element loads.

The source change, and the measured result before and after (scores, the judge used):

Judged with `fast_judge.py` (the app's judge-worker), confirmed in the app.
- The m2c draft (505) rewritten as plain C with a typed track record (`f32 *keys; f32 *vals; u8 count;` twice), two
  float pointers walked by `*out++ = w0 * *a++ + w1 * *b++;`: 500. The weights are still reloaded inside the loop:
  they are address-taken, so they live in the frame, and the store through `out` may alias them, so loop.c leaves
  the loads in the loop.
- `k0 = w0; k1 = w1;` before the loop, the loop reading `k0`/`k1`: 60. Only the counter's `move $zero` and the index
  load are swapped.
- The counter start moved out of `for (i = 0; ...)` to the first statement after the call and wrapped in a one-shot
  scope, `do { i = 0; } while (0);`, the header left `for (; i < 3; i++)`: 0 (depth 1, 2 or 3 alike). decomp-repair's
  `loop_weight_scope` emits exactly that from the `i = 0;` statement form (prove_chain, one step).

Failed experiments that would otherwise be repeated:

- All 120 orders of the five statements between the call and the loop (`i = 0`, the two copies, the two row
  pointers): identical code, 60. The order is decided by the scope, not by statement order.
- The scoped start placed right above the `for` (after the copies and pointers): 645. It has to head the run.
- From the `for (i = 0; ...)` header form, prove_chain `--families all` (400 judged) finds nothing below 60, and
  `loop_weight_scope` makes no child: its counter-start scan only takes `v = N;` after `;`, `{` or `}`.

What is controlled evidence and what is one function:

One function. The two library gaps are on the repair list: 1797913418-0d66 (out-parameter reads copied into
register locals before a loop) and 1797913418-b300 (`counter_init_scopes` misses a `for` header start).
