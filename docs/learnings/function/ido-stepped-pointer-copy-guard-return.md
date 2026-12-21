---
title: IDO -O1 a second pointer local that only imitated the reload after an early return
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 36-instruction timer callback of an N64 racing game, `ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul -woff 649,838,712`. It steps a counter behind a pointer field, returns below one limit, and tests a
second limit. The target spills the pointer once, then loads it and the counter again for each of the two tests.

The source change, and the measured result before and after (scores, the judge used):

The saved best scored 431 under its own `-mips2` profile and 101 under the flags above (fast_judge). Its only
rows were an extra `sw $t7, 0x18($sp)` and the slot that follows from it: m2c's second pointer had a home of its own.

```c
t = E; s = t; *t = *t + 1; if (*t >= K) { if (*s >= L) { ... } g(s); }     /* 101 */
s = E; *s += 1; if (*s < K) { return; } if (*s >= L) { ... } g(s);         /* 0 */
```

The second name was what made the compiler load again for the second test; the early return does it without one.
The early return alone stays 101; the pointer folded alone is 515 (the second test reuses the first one's load); with the early return it is 0 (fast_judge,
then the app's trial, applied to this function only). An empty `do { } while (0);` in front of the second test is 0 too, which
fits the label explanation in ido-o1-guard-returns-reload-parameter.md (a hypothesis: IDO has no source).

Library: the rule `ido_stepped_copy_guard_return` (decomp-repair #3845) offers both edits as one child.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` from the 101: 223 children, none better. From the folded 515, `ido_guard_return_split`
  gives 0, but a greedy chain never takes the fold.
- `!(*s < K)` as the condition: 515. The second test read through a `volatile` cast: 365.

What is controlled evidence and what is one function:

One function. A 106-instruction callback of the same game needed the same flags too, and there the only C edit was dropping a
parameter the target never homes (420 under its own profile, 120 under these flags, 0; the family `unused_parameter_drop`).
