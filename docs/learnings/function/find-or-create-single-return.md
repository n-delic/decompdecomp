---
title: a find-or-create loader returns once, after the guard
kind: function
compiler: gcc-2.7.2-kmc -O2 -g
evidence: verified
date: 2026-12-22
---

A 55-instruction named-resource loader: look the name up, create the record when it is missing, return it. KMC GCC
2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. In the target the lookup's result goes to `$s1`, then
`bnez $s1, L; move $v0, $s1`: the found value is returned, and the created record lands in the same `$s1`.

The source change, on the app's judge: the saved best kept two locals and `return NULL;` for the found path (477
under `-g`; 637 under the old flags). One local for both (`pointer_local_reuse`): 412. One `return v;` after the
`if (v == NULL) { ... }` instead of `return v;` inside it and `return NULL;` after it: 0 (decomp-repair
`null_arm_return_after_guard`). Without `-g` the same source judged 160.

Failed: returning the found value while keeping the second local (737, 577). The saved `return NULL;` was a
different program from the target's.

One function; the rule applies only where the target's branch delay slot moves the tested register into `$v0`.
