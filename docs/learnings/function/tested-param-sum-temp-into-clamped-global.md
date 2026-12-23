---
title: A clamped global channel is computed in its store and tested by the global (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 60-instruction N64 leaf colour setter: three parameters plus a constant, each stored to a global, clamped to 1.0
and copied to a second global. Compiler: KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

m2c's draft holds each sum in a temporary computed early, stores it later and tests the temporary. Writing
`G = arg + K; if (G > 1.0f) G = 1.0f;` for each channel is exact with `-g` (saved best 1255 under `-g` -> 0; one
channel 950, two 40). Repair: decomp-repair rule `tested_param_sum_temp_into_store` (#4846).

Failed: the same source without `-g` scores 1260, and `-g -fno-schedule-insns2` 445.

Evidence is this one function, judged by the app.
