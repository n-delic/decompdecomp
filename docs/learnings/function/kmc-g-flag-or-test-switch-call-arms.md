---
title: A flag set from a float compare and a switch that stages one call's arguments
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function looked like: a 186-instruction sound-cue function (`-G0 -mips3 -mgp32 -mfp32 -O2 -g`). Empty delay
slots and `nop` after `mtc1` pointed at `-g`; the saved best under plain `-O2` scored 2865, under `-g` 1155.

The source change (judge: the app's, score 0):

- `v = 1; if (f != -1.0f) v = 0; if ((~x != 0) | v)` written as `if ((~x != 0) | (f == -1.0f))`
  (decomp-repair `flag_set_compare_into_or_test`; 1155 -> 420).
- A `switch` whose arms set two locals for one call after it written with the call in each arm, `g(p->id, 1);` /
  `g(p->id, 0);`: GCC merges the `jal`, each arm loads its own arguments (`switch_arm_arguments_call_into_arms`; -> 110).
- A global loaded with `lwc1` and then `cvt.s.w` is an `s32`, not `f32` (`converted_int_extern_divisor_local`; -> 10).
- The last row, a `beqz` one instruction short of the target's past `mtc1; nop`: `value = 200.0f;` before
  `q = p->q;`, not after (the scheduler still emits the load first; `repeated_block_order_swap_one`; -> 0).

Failed experiments: a ternary or a negated `if`/`else` for the earlier `v = arg; if (flag) v = 1.0f;` scored worse.

Controlled evidence: one function.
