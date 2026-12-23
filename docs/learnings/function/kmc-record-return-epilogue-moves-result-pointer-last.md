---
title: KMC GCC 2.7.2 returning a record copies it, then moves the result pointer to v0
kind: function
compiler: KMC GCC 2.7.2
evidence: observation
date: 2026-12-23
---

An N64 spline sampler (135 instructions, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`) returning a two-float record. The target
ends `lw; lw; sw 0($s2); sw 4($s2); move $v0, $s2`.

m2c's `f32 *f(f32 *out, ..)` with a record copy and `return out;` moves `$s2` into `$v0` before the copy (80, 6 rows).
`Vec2f f(..)` with `return result;`, `return g(..);` for the forwarding calls and record-typed stack locals is exact (0).

Failed: the record return with the old `f32 sp[2]` locals reached through casts (3519).

In the same function, scaling a `f32 v[2]` through two product temporaries differs from `v[0] *= t; v[1] *= t;` (256 and 80).

Evidence is one function.
