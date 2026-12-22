---
title: a -g gain setter rereads its child count at every test (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-22
---

A 58-instruction N64 function setting a float on an object, its child voices and their sounds. Saved best under
`-G0 -mips3 -mgp32 -mfp32 -O2`: 240. Its score under the same flags plus `-g` was 220; the same C written plainly was
160 without `-g` and 0 with it.

The source change (app judge, per-function profile `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): the field reads are written at
each use (`if (p->count == 0) return; if (p->count == 1) ... for (i = 0; i < p->count; i++)`, and the second loop's
limit `for (i = 0; i < e->num; i++)`), plain `for` loops, three locals, no fence and no unused `volatile` local.

For the permuter: decomp-repair rule `stored_read_reread_at_tests` (from the saved best 220 -> 100), then
`loop_weight_scope` 100 -> 0.

Failed experiments: inlining the count alone (220) or the loop limit alone changed little or nothing; both together 160.
The existing families from the saved best stopped at 120 within a 250-variant cap.

One function; not a controlled experiment.
