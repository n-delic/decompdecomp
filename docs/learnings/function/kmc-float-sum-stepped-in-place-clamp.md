---
title: A float sum of two table reads clamped at zero is the local stepped in place (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 21-instruction leaf in an N64 racing game (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, the function's own
profile): a float table entry indexed by the car type plus a per-class float looked up through a signed-byte class
table, clamped to zero and returned. Target: `lwc1 $f2` (first table), `lwc1 $f0` (second), `add.s $f2, $f2, $f0`,
`mtc1 $zero, $f0`, `c.lt.s $f2, $f0`, `bc1tl` with `mov.s $f2, $f0` in its slot, `jr $ra; mov.s $f0, $f2`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed by `compile_and_diff`):
- `f32 value = A[i] + B[C[i]]; if (value < 0.0f) { value = 0.0f; } return value;`: 220 (the first load, the add and
  the clamp's `mov.s` one float register round: `$f0`/`$f2`/`$f4`).
- The same with the declaration apart (`value = A[i] + B[C[i]];`): 220.
- `value = A[i]; value += B[C[i]];` then the same clamp: 0. Reading the class byte into an `s32` local first and then
  stepping also gives 0.
The function's matched twin in the same game (a car setup value, 76% similar) was already written in the stepped form.
decomp-repair rule `float_sum_stepped_in_place` (PR RetroReversing/decomp-repair#3985) makes the edit: one child,
220 -> 0, on both spellings.

Failed experiments that would otherwise be repeated:

- The saved best (10) reached its score with an unfaithful shape: a result local set only in the clamp's arm
  (`var = sum; var = 0.0f;`) inside a `do { } while (0)`, returned uninitialised otherwise. Don't tune it.
- `return value < 0.0f ? 0.0f : value;`: 230. `if (value < 0.0f) return 0.0f;`: 405. A `zero` local: 220. A separate
  result local: 220. `value += 0.0f;` between the two reads (the twin's draft had one): 600.
- `prove_chain --families all` from the one-expression form: 215 (`float_compare_direction_restore`), then stuck.

What is controlled evidence and what is one function:

One function (plus its twin's matched spelling). Why the stepped local keeps every value in one register is a
hypothesis: the one-expression sum gets a pseudo of its own copied into the local, the stepped form makes the local the
add's destination.
