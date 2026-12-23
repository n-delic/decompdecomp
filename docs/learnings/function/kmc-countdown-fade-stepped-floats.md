---
title: A countdown fade in one float local, stepped a statement at a time (KMC GCC 2.7.2 -O2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 210-instruction N64 per-frame HUD function with two copies of a fade: a u16 time converted as unsigned, scaled,
less the frame time, less 0.25 (double), clamped, then `1.0f - t * 2.5f` passed to a setter. Saved best 1980 (wrong
profile), 620 under the `-g` profile its neighbours use.

Exact (flags `-G0 -mips3 -mgp32 -mfp32 -O2 -g`):

- one `f32 t`: `t = (f32) time() * (1.0f / 60.0f); t -= arg0; t -= 0.25;` (the one-expression form is 200 -> 50 worse);
- `t *= 2.5f; setTimerState(1.0f - t, 1);`, with the call written in each arm in place of m2c's `goto` into one call;
- the time function declared `u32` (its `bgez` plus 2^32 ladder), the blink tail written in each arm (cross-jumped).

Alone, the scale step is worse (50 -> 120); it pays only with the call copied into the arms (then 0). Rules:
decomp-repair `float_promoted_difference_stepped`, `float_scaled_complement_stepped`, then `goto_paths_written_out`.
