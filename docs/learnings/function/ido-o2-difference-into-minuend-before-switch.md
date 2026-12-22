---
title: IDO -O2 colour conversion: the difference taken in place before the switch, and a clamp that tests the wrong field
kind: function
compiler: IDO 5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 204-instruction N64 leaf that turns a red/green/blue record into hue, lightness and saturation. It sat at 13530 under the
project's `-O1 -mips1` through 100 attempts; `ldc1`, `bc1fl`, filled slots and constants kept in registers say `-O2 -mips2`,
where the same saved C is 5213 and a typed rewrite 1775. Final score 0, recorded by the app, no scaffolding.

What decided it, from the typed rewrite (the app's judge):

- `if (c->r < 0.0) { c->r = 0.0f; } if (c->r < 0.0) { c->g = 0.0f; }`: the second clamp tests the first field again, a bug of
  the source. The target shows it as `swc1 $fa0, 0x0($a0); lwc1 $ft2, 0x0($a0)` with the compare repeated in the
  branch-likely's slot. 1775 -> 1025.
- `max -= min;` right before the `switch`, the cases dividing by `max`. The target loads the difference once from its unnamed
  slot into the maximum's register (`beqz $v0; lwc1 $fv0, 0x4($sp)`), ours reloaded it in every case. 1025 -> 0. The
  earlier uses may read `delta` or `max - min`: the output is the same.
- `max = 0.0f; min = 1.0f;` as initialisers at the function's head (m2c writes them where each is first compared): 5052 -> 3602.
- The field reads and the difference are written as expressions; uopt makes the frame homes at `0x0`, `0x4` and `0x8($sp)`
  itself. `idx` is unset on one path and is the third local declared (`0x1C` in a frame of `0x28`).

Failed on the 1025 source, so not worth repeating: all 64 choices of `delta` or `max - min` at the six uses (none under 1025), the
difference recomputed into `delta` before the `switch`, a new local for it (1029, propagated away), `max = delta` (911: the copy
ties the two ranges and moves every float register), `min` as the target (911; 100 when nothing else names the difference),
an `else if` ladder (2290), `h += 2.0` as its own statement (1425), `2.0 + (max + min)` (2213).

Eight rules in decomp-repair #4507 carry the saved best from 5213 to 2, with the library's `embedded_if_tree_switch` on
the way and `allocation_lever` for the last step to 0: `float_start_values_to_function_head`,
`repeated_clamp_tests_first_field`, `difference_into_minuend_before_switch`, `float_field_reads_in_running_extremes`,
`float_difference_double_copy_inline`, `float_sum_local_written_at_uses`, `float_constant_sum_before_last_term`,
`unset_path_scalar_one_local`.

What is one function: all of it. That an in-place update gets a register where a copy does not is measured here only.
