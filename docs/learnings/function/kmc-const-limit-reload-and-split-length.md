---
title: A const limit read passes the field store, and a squared length split across a load
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 180-instruction N64 path follower: move by `direction * speed`, test the squared distance to the next
waypoint, clamp the speed against limits read through a pointer in its record, and steer with dot products. Built
with `-g`, as its matched neighbours. The target reloads the limits pointer after the speed's sum, loads the limit
before the speed is stored, and keeps every squared length and dot product in `$f4`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. Saved best 1155 (635 under `-g`), then:

- `F += G; if (*(const f32 *) &limit <= F) { F = limit; }` in place of the temporaries: 415. The stored field
  invalidates cse's memory of the record pointer (so it is loaded again), and the `const` read is
  `RTX_UNCHANGING_P`, so the scheduler moves it above the store and reorg takes the store for the branch's slot.
- `len = x * x;` before y is computed, `len += y * y;`, and `len = dot;` before each dot test: 80.
- The stride-8 table read as a member array of a record (`((R *) p)->e[i].v`), not `p + i * 8`: 60
  (`addu $v0, $s0, $v0`, base first).
- A store of a stack element written before the counter's step through a temporary: 0.

decomp-repair rules `clamp_field_step_const_limit`, `split_length_accumulator`, `stride8_float_record_element`,
`store_before_counter_step` (PR #4735) walk this chain from the saved best.

Failed experiments that would otherwise be repeated:

Without `const`, every spelling of the clamp (compound assignment, `>=` or `<=`, ternaries, the store inside the
condition) stayed at 1680 or worse in a typed rewrite: the limit's load stays behind the store. Writing only one
of the split length and the dot accumulator stayed above 400 after the clamp.

What is controlled evidence and what is one function:

One function. The `const` explanation follows GCC's `RTX_UNCHANGING_P` rule and is a hypothesis about the
game's source.
