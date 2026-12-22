---
title: a goto-only switch arm written inside its if block (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 91-instruction open/close state machine in an N64 game: one dispatch for positive speed, one for the rest. m2c's
saved draft (score 940 under -g, 1100 under the project's -O2) put the positive side's "count up" arm after the other
side's dispatch, reached by `goto`. The matched neighbours were built with -g.

- -g alone on the draft: 940. Writing each arm's call in place of the shared `goto call` alone: no change.
- Moving the labelled arm back to the end of the positive `if` block **and** writing the last test as
  `if (s == 3) { goto st3; } return;` instead of `if (s != 3) { return; } goto st3;`: 160 (either alone: no gain).
- The last 160 was the order of the three stores of one arm (state, frame count, then the frame byte):
  `late_load_store_hoist` and `goto_exit_tail_copy` find it. Both rows of that fix are exact with the plain
  twin-shaped C (direct call and `return;` in each arm).

The rewrite is decomp-repair's `labelled_arm_into_goto_block` rule. One function is the evidence; the rule's polarity
half is not known to help on its own.
