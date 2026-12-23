---
title: a ground-normal lookup's early-return guard, float zero arguments and three-float frame slots (KMC GCC 2.7.2 -O2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An 83-instruction N64 function (hydro-thunder, 0x80215B30): find the cell, then either return a sample of its
height, or also build a ground normal from two stack vectors. The project default scored 2415; the function needs
`-g` (its neighbours have it).

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (fast_judge.py).

- The target places the call for the "no output" case after the long arm. Source: `if (out == NULL) { return
  sample(0, ...); }` followed by the long code, not `if (out != NULL) { ... return h; } return sample(...)`.
  Alone this is the library's `guard_shape`: 1290 -> 510.
- The callee gets `mtc1 $zero; mfc1 $a1; move $a2,$a1; lui $a3,0x3f80`: its parameters are `f32`, the zeros `0.0f`
  (an `s32` prototype gives `move $a1,$zero`). With that, the guard step alone gives 5.
- Both stack vectors are three floats. m2c typed them `void *sp18;` (address only) and `f32 sp28[5];`. Retyping
  `f32 sp18[3]; f32 sp28[3];` takes 5 -> 0; either alone is worse (14, 19). Rule
  `frame_address_scalar_vec3_pair` (decomp-repair #5086).

Failed experiments that would otherwise be repeated:

`if (out != NULL) {...} else {...}` forms with one or two `return`s stayed at 920 to 977.

What is controlled evidence and what is one function:

One function.
