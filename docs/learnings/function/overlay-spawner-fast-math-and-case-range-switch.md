---
title: An overlay spawner's bare sqrt.s is -ffast-math, and its two-compare range test is a case-range switch
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -ffast-math
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 532-instruction N64 function in an overlay linked without its KSEG0 bit (code at 0x802ABC34, literal pool at
0x00216578..0x002165F0, read from the ROM at `(addr | 0x80000000) - 0x7E410420`). It handles three modes of an
actor: mode 1 spawns two rings of effects in counted loops, then either latches onto a target (a `switch` on a
lookup's result) or picks a random point around the camera, three times `d = rand(150); d += d < 0 ? -70 : 70`;
mode 2 transforms a mesh vertex by a 3x3 matrix and aims an emitter with two `atan2`s of a `sqrt.s`; mode 0 aims
the emitter the same way from another vertex. The function's profile was the project's (no `-ffast-math`); the
match added `-ffast-math` per function (`suggest` with compiler, flags and source given; no ranges).

The source change, and the measured result before and after (scores, the judge used):

App fast judge (`fast_judge.py`), rows counted without the display-only pool rows; the app's `suggest` confirmed the
end state (matched, 0).

| step | edit | score / real rows |
|---|---|---|
| 0 | saved best (m2c draft, raw `*(f32 *)0x2165xx` reads, gotos between the two random arms) | 4275 |
| 1 | a rewrite from the assembly: typed actor record, float literals for every pool word, `sqrtf` declared `f32 sqrtf(f32)`, the lookup's range test as `switch (v) { case 4: case 5: case 6: ...; default: ... }` | 13890 / 168 rows (pool rows charged) |
| 2 | the link pointer read once into a local before its NULL test, `f30 = f2C = K` (the target stores 0x2C first), the 0x216BFE halfword as `extern s16 D_00216BFE` | 12765 / 156 |
| 3 | `-ffast-math` (per function) and one float temporary for the random offsets (it shared names with the matrix block's x/y/z, which interfere) | 9790 / 10 |
| 4 | each random arm's z store written before its `f30 = f2C = 80.0f` | 0 |

Why the steps work:
- GCC 2.x expands `sqrtf` to `sqrt.s`, a NaN self-compare (`c.eq.s $f0, $f0`) and a library call for errno; the
  target's bare `sqrt.s` is `-ffast-math`, as in the game's two other matched square roots. The app's preflight
  probe for it was KMC-only and also skipped any target that calls `sqrtf`: this game names its two-argument
  arctangent at 0x8011B7E0 `sqrtf`. The probe now reads the missing self-compare and runs for every GCC
  (`profile_hypotheses.gcc_sqrt_probe`).
- `v < 7 && v >= 4` is folded to `addiu -4; sltiu 3` whatever its spelling; the target's `move $v1, $v0; slti 7;
  beqz; slti 4; bnez` to one label is stmt.c's case-range node, tested bound by bound. decomp-repair
  `split_range_case_switch` (PR 2855) writes the switch: from the matched source with the `&&` put back (21 rows) its
  child is exact; on the m2c best it took 2355 -> 1590 (scored under the new profile).
- The two arms of random offsets are written out in full in each arm; jump2 cross-jumps their third component, so
  the pool holds its -70/+70 pair once. Separate locals per arm (m2c's `var_f2` .. `var_f2_6`) are as good as one.

Failed experiments that would otherwise be repeated:
- One `x`, `y`, `z` for both the random arms and the matrix product: they interfere in the matrix block and take
  $f4/$f5/$f12 instead of $f2 (35 rows).
- The z store after `f30 = f2C = 80.0f` (10 rows), and `f2C = f30 = K` (the 0x30 store first).

What is controlled evidence and what is one function:
One function. The case-range order (the high bound first, then the low, both to `default`) is stmt.c
`emit_case_nodes` in the gcc-2.8.1-pm source; SN's cc1n64 has no public source, so that it does the same is an
inference from the target. The ablations are single reverts from the exact source in the app's fast judge.
