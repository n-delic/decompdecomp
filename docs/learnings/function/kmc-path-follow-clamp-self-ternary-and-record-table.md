---
title: KMC GCC 2.7.2 path follower: a two-sided clamp assigned back into its value, and a path table as a record array
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: nested_guard_clamp_self_ternary, minus_step, sqrtf_nan_fallback
---

What the function (or case) looked like and the exact compiler and flags:

A 170-instruction leaf-calling function of an N64 racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the
project's own profile): it walks path points from the racer's segment while a distance stays positive (`getNextSegmentIndex`,
the builtin `sqrtf` of a squared 3D difference), turns the overshoot into a 0..1 fraction, clamps it and interpolates
three coordinates into the racer. The target reads the racer from `$a1` (`addu $s3, $a1, $zero`) and the matched
caller passes two arguments. The path table is read `lw %lo(T)` at `track * 8`, then `+ seg * 8` (in the loop as
`sll 16; sra 13` of the `s16` index). The clamp compiles to `bc1t`, then `bc1f` with `mov.s $fv0, $ft0` in its slot.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's exact judge (`fast_judge.py`, confirmed by `compile_and_diff`).
- Saved best: m2c's draft with one parameter: 3254.
- A typed rewrite (two parameters, `typedef struct { s16 x, y, z, pad; } PathPoint; typedef struct { PathPoint *points;
  s32 pad; } PathTable; extern PathTable D_8015325C[];`, `&D_8015325C[racer->track].points[seg]`, a plain `while (dist >
  0.0f)`, `sqrtf` once) with the clamp as `if (t < 0) t = 0; else if (t > 1) t = 1;`: 665.
- The clamp as `t = (t < 0.0f) ? 0.0f : (t > 1.0f) ? 1.0f : t;`, the lerps reading `t`: 20. m2c's nested form
  (`u = 0; if (!(t < 0)) { u = t; if (t > 1) u = 1; }`) is 580; `t = <ternary>; u = t;` is 20 as well
  (decomp-repair rule `nested_guard_clamp_self_ternary`, RetroReversing/decomp-repair#4352).
- `dist = racer->dist + 80.0f - len;` as `dist = racer->dist + 80.0f; dist -= len;`: 0 (the app's local repairs found
  it from the 20, family `minus_step`). The target computes the sum straight into `$fs0` and subtracts in place.

Failed experiments that would otherwise be repeated:

- The ternary kept in a result local of its own (`u = (t < 0) ? 0 : (t > 1) ? 1 : t;`) and `u = t = <ternary>;`: 525,
  no better than the if/else-if form. The clamped value itself has to take the result.
- `if (!(t < 0)) { u = t; if (t > 1) u = 1; }` (m2c's form, typed): 580; `if/else if/else` into `u`: 525.
- On m2c's draft, the table as casts at each use (`&((Row *)&D_8015325C)[k].p[i]`) with the extern left `s32`: 1581;
  the extern itself has to be the record array (517 -> 0 from the library's own faithful chain).
- The loop as m2c's `if (c) { do { } while (c); }` against `while (c) { }`: no difference (0 both ways).
- One parameter instead of two on the otherwise matching source: 5 (prologue register rows).

What is controlled evidence and what is one function:

One function. The clamp rewrite was checked on two sources of it (the typed rewrite 580 -> 20, m2c's draft 1901 ->
1416). Still missing from the library (repair list): the record-table retype with its extern (1797944422-fef6), a
leading unused parameter in `unused_parameter_insert` (1797944423-8087), and `entry_web_split` splitting a local that a
loop which may not run leaves to be read afterwards (1797944423-9835; it made a chain from the draft end on an
unfaithful source).
