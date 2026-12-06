---
title: Separate two loop skip edges and retain the bound through the exit
kind: function
compiler: SN GCC 2.7.2
evidence: controlled
date: 2026-12-05
---

An N64 traversal skipped a cell when either of two predicates failed. The saved code used a combined guard and a shared column increment. On the matching profile, putting the same increment and `continue` directly on each failed predicate kept predicate order and performed the increment once per path. This changed nine register rows and took the isolated score from 50 to 5.

The matching profile was `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`. A separate earlier saved source under the KMC profile scored 1010. The SN profile was applied after the exact trial.

The archived SN trials at scores 5 and 0 differ by one source statement. Immediately after reading the next outer-loop pointer, the exact version checks `if (!next) { if (bound <= 0) return; }` before the loop's `while (next)`. When the pointer is null, loop exhaustion already returns from this void function. The redundant test emits no extra instructions. It changes the source lifetime of the original bound, and the linked result uses the target's `t2` for the remaining guard operand. The compiler mechanism remains a hypothesis. The redundant exit is source scaffolding and was measured for this function only.
