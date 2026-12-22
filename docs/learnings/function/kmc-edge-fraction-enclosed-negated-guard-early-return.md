---
title: a negated guard at the end of an if block written as early returns (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 90-instruction N64 leaf returning how far
along an edge a point crosses (two dot products over eight stack floats, two range tests, a divide, a clamp to 0..1).
gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g; without -g the target's unfilled nops and `bc1tl` do not come out.

The source change, and the measured result before and after (app judge-worker, confirmed by the app): m2c's draft under
-g 395. `if (!(t < 0.0f)) { if (t > 1.0f) { return 1.0f; } return t; } } return 0.0f;` written as
`if (t < 0.0f) { return 0.0f; } ..` in the same block: 100. Then the two `v = 1; if (!(..)) v = 0;` flags joined by
`|` written as one `||` test: 0. A plain typed rewrite in the matched twin's shape was 0 at the first compile.

Failed experiments that would otherwise be repeated: the `||` change alone on the draft is worse (395 -> 435), so a
greedy search needs the guard change first. prove_chain over all families stopped at 390 without it.

What is controlled evidence and what is one function: the steps are measured on one function. The rewrite is
decomp-repair rule `tail_guard_literal_early_return` (PR 4738), then the family `const_init_sink_to_branch`.
