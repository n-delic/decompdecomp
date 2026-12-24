---
title: SN 2.8.1 counted loop tested at its head, and a counter stepped after the call that passes it
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-24
---

A 196-instruction N64 player load with a three-pass loop that calls a serialiser with the pass number. m2c kept a
flag (`f = 0 < 3; i = 0; while (1) { if (f != 0) { ...; i += 1; ...; f = i < 3; } else { break; } }`) and put the
step above the call that takes `i`.

Both changes, on the saved best, judged by the app's judge:

- the test written from the counter (`if (i < 3)`): 350 -> 140;
- `i += 1;` moved after the call `g(.., i);`, as the target copies the counter into `$a2` before stepping it: 210 alone
  (with the flag still there), 0 with the first change. The earlier C passed one more than the game does.

Repairs: decomp-repair rules `m2c_flag_while_counter_test` and `counter_step_after_passing_call` (PR 5264). One
function, so evidence that the two shapes occur together is an observation.
