---
title: KMC -g guarded pop of a logged step: decrement the global itself
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 14-instruction N64 pop: hang while the global count is 0, decrement it, return the table entry at the new count.
The target ends `lw; jr $ra; nop`: `-g` leaves the slot empty, as its matched neighbours do.

The saved best (265, project flags) held the count in locals (`v = G; t = v - 1; if (v == 0) {...} v = t; G = v;
return A[v];`): 160 as `if (G == 0) {...} G--; return A[G];` under the same flags, 105 as saved with `-g` added,
and 0 with both.

Failed with `-g`: a single local (`v--; G = v;`) 200; storing and indexing by the temporary 270.

One function. decomp-repair rule `global_copy_guard_step` (#4509) writes the compound step.
