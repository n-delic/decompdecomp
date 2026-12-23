---
title: kmc gcc -g case arm guard form decides where the shared failure block sits
kind: finding
compiler: gcc-2.7.2-kmc -O2 -g
evidence: observation
date: 2026-12-23
---

A 161-instruction N64 vehicle part constructor (`-G0 -mips3 -mgp32 -mfp32 -O2 -g`): two `switch` arms load a model
each, then store, test it and copy a vector from it. The target has one shared call and one failure block after the
second arm's test.

With `if (p == NULL) { goto fail; } rest; break;` in both arms (`fail:` in an earlier block) the judge scored 530.
With `if (p != NULL) { rest; break; } obj->state = 0; return;` in both arms it scored 0. Inline
`obj->state = 0; return;` inside `== NULL` arms did not merge the two arms (950). Placing `unk0 = arg1 * 4` before the
constant stores fixed an `sll` order row (590 to 530).

This is one function. The rewrite is the decomp-repair rule `switch_case_goto_fail_guard_inverted`.
