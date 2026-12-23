---
title: m2c three-case goto ladder with a shared call, and float bits passed through an int prototype
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 122-instruction N64 loop over effect slots, `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (app judge). The saved best was m2c's
draft at 3078 (2518 under -g).

A plain rewrite with typed records scored 0: `for` over a typed pointer array, `switch ((count + offset) % 3)` with
one call per case, a `void setParam(char *, f32)` prototype and the call written in each arm of `if`/`else`.
The same source with the float chosen by `?:` as the argument scored 325 (`ternary_call_arms` takes it to 0).

m2c wrote the three-case switch as `if (t == 1) { ...; goto L; } if (t != 0) { if (t != 2) ... else goto L; } else
{ ...; L: f(v, a); }`; `goto_ladder_switch` needs four cases. decomp-repair rule
`m2c_ladder_shared_call_three_case_switch` (#5137) rewrites it (2518 -> 1068 on the draft). The `(s32)` cast on a float
passed through an `int` prototype is still open (repair request 1798051583-363f).

One function; the scores are measured, the general applicability is not.
