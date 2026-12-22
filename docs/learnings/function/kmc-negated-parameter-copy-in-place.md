---
title: kmc negated parameter copy in place
kind: function
compiler: KMC GCC 2.7.2
evidence: observation
date: 2026-12-22
---

A 36-instruction N64 integer formatter: it negates a signed argument when a second argument is zero, fills a buffer
backwards through a helper, and returns the start. KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

m2c's `var_v0 = arg0; ... var_v0 = -arg0;` written as `arg0` modified in place: 290 to 0 under `-g` (app's judge).
Without `-g` the saved best was 450 and the in-place source 160. The copy prefers `$a1`, where it is passed to the
helper, and pushes the second argument out of it (`move $a1,$a0` where the target has `move $v0,$a0`).

Failed: an unused `f32` second parameter with `s8` for the flag scored 95 under `-g` but moves the second argument to
`$a2`, so it is not the signature. `!arg1 && arg0 < 0` in one condition is branchless here; the target has two branches.

One function. The rewrite is decomp-repair's `rules/negated_parameter_copy_macro.json`; its child was judged 0.
