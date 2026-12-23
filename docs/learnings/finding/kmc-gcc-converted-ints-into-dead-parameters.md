---
title: kmc gcc converted ints packed into a colour go back into the dead parameters
kind: finding
compiler: gcc-2.7.2-kmc -O2 -g
evidence: verified
date: 2026-12-23
---

A function that scales three integer channels to floats, applies `pow`, clamps, and packs them as
`(r << 11 | g << 6 | b << 1) & 0xFFFE` (`-G0 -mips3 -mgp32 -mfp32 -O2 -g`). With the converted values in fresh `s32`
locals the judge said 35: the converts took `$v0`, `$v1`, `$a0` where the target takes `$v1`, `$a0`, `$a1` and builds
the result in `$v0`.

Storing them back into the parameters, which nothing reads again (`arg0 = r * 32.0; arg1 = g * 32.0;
arg2 = b * 32.0;`), judged 0. `register` locals, an inline packing function and a `color` local stayed at 35.
The `f64` constants were plain literals (32.0, 0.75, 1.0), not `extern` data.

One function. decomp-repair rule `packed_conversions_into_dead_parameters`.
