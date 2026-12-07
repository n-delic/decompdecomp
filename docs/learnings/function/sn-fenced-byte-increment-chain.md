---
title: A one-shot fence preserves the scratch register of a chained byte increment
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-05
---

A 98-instruction record-fill routine used a shared word local in several switch arms.
After the switch, its saved C reused that local in a chained increment of an unsigned
phase byte. The outer byte result was then stored back to the phase byte and used in
the wraparound check. The linked judge scored 15. Only the final scratch register
differed. The compiler loaded the byte in `$a0` and incremented from it into `$v0`,
while the target loaded and incremented in `$v0`.

The following change left the value conversions, store and wraparound check in place.
The one-shot compound executes the chained assignment once.

```c
do { next = (fill = phase + 1); } while (0);
phase = next;
if (next >= limit) phase = 0;
```

The isolated judge and running app both verified 0 under the unchanged profile.
Fencing just the inner assignment and placing the outer copy after it still scored
15. Reusing the loop index scored 485. A saved 35-point alternative matched the tail
but chose the wrong switch-dispatch register. These are controlled measurements on
one function. The loop note may change how the optimizer carries the reused local
into the tail. The measured result leaves that pass-level explanation as a hypothesis.
