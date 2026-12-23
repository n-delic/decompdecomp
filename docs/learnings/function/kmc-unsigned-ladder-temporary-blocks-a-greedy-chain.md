---
title: An unsigned-to-float ladder kept in an f64 temporary hides the next fix (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 136-instruction N64 function placing a point beside a vehicle or on a track point (func_801AFE48, hydro-thunder).
The saved best scored 4707 under the default profile, m2c's `t = (f64) arg0; if (arg0 < 0) { t += D_802683D8; }`
twice and a stored side vector that the sums did not read back.

Under `-g` (the matched neighbours' profile; 4547) the conversion written as `(f32) (u32) arg0` where the value is
read gives 2445, the library's chain then reaches 0, and a plain typed rewrite was 0 as well. `-g` is required: the
same C under the default profile is not exact.

`unsigned_double_bias_fold` turns the ladder into `t = (f64) (u32) arg0;` and keeps the temporary, which scores the
same (4547), so a greedy chain drops it. decomp-repair rule `unsigned_double_ladder_into_read` removes the
temporary in the same step.
