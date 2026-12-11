---
title: SN GCC signed halfword clamp and shared threshold
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 37-instruction N64 routine has two branches that conditionally
clamp a negative signed halfword. Each branch computes a threshold
predicate and passes it to a shared continuation that may zero the
same halfword. The draft computed the predicate in both clamp arms,
using the saved value on the nonnegative path and reloading after the
store on the negative path.

Keeping the conditional store and placing a single source comparison
after it gave the following linked ROM-judge scores.

| Source shape | Score |
| --- | ---: |
| Saved draft under the SN profile | 1000 |
| Share the threshold in the first branch only | 500 |
| Share the threshold in the second branch only | 660 |
| Share both thresholds | 0 |

The exact target uses `bgezl` or `bgez` with the threshold comparison
in its delay slot. The negative path stores the clamp value before
reloading and comparing it. The emitted instructions keep distinct
paths even though the corrected C has one comparison per branch.
The compiler pass responsible for this shape remains unverified.

The rewrite requires the same signed-width object in both paths,
a matching one-use snapshot pattern, and ordinary memory. On the
nonnegative path the comparison rereads the object without an
intervening store or call. The negative path still stores before
the comparison. Changing reads of volatile or atomic storage
would change the program's observable accesses. A synthetic check
compared both modes across every signed-halfword input.
