---
title: KMC 2.7.2 car update, wheel loops: held vector element, selected call pointer, arm temporary, loop pointer order
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 431-instruction N64 racing-game car update (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own
profile): re-squares the 3x3 orientation matrix to an up vector, integrates velocity into position, clamps yaw rate,
re-normalises the matrix every 1024 frames, then two loops of four wheels that each copy a vector, transform it
by the matrix (`multiplyVec3ByMat3`) and add the position. The saved best was m2c's draft at 3215.

The source change, and the measured result before and after (scores, the judge used):

The draft was not tuned: a typed rewrite (one `Car` record with `f32 mat[3][3]` at 0x324, `pos[3]` at 0x248,
`[4][3]` wheel arrays) written from the target scored 8480 at first, then, all with `fast_judge` (the app's judge):

- `pos[i] = a[i] + pos[i]` (the product first), the `dir == 0` arm's literal first: 6625.
- Explicit `dst` / `src` pointers in the wheel loops, `fabsf()` for `abs.s`, the literal picked by a ternary: 1555.
- `car->rot[1] = car->dir ? -5.0f : 5.0f;` (5.0 is loaded first and stored in a `beql` slot): 1115.
- The min-search loop's counter a variable of its own (the target keeps it in `$a0`, not a saved register): 1100.
- In the second wheel loop, `src[0]` held in a float local the copy, the test and the arm read (`x = src[0]; a[0] = x;
  .. if (lean * x > 0.0f) { a[0] = x + lean; }`): 365. Read three times through the pointer it is loaded again after
  the copy's stores. decomp-repair rule `vector_copy_first_element_held`.
- `lean - 0.3f` / `0.3f - lean` written into their own temporary before `lean = d * 3.0f`: 350. One variable put the
  arms' subtractions in `$fs0`. Rule `arm_self_update_scale_temp`.
- The call's argument a pointer of its own set in both arms (`p = a;` / `else p = src;`) instead of re-pointing
  `src` in one arm: 245. Rule `arm_pointer_select_local`.
- `dst = car->wheelPos[i];` as the first statement of the first wheel loop, before `src = car->model->wheel[i];`: 0.
  The order decides which strength-reduced offset takes `$s3`/`$s4`/`$s5`; the library's `store_run_move` finds it
  (twice) once prove_chain's 400-variant cap is lifted.

Failed experiments that would otherwise be repeated:

- `a[1] = car->susp[i] + src[1]` (operands swapped): 260. The `dst` assignment between the copies or inside the
  call's argument list: 245, unchanged. No `src` pointer at all in the first loop (`car->model->wheel[i][k]` each
  time): 1935, the model pointer is reloaded per element.
- With `x` held but without `p` and `d`: 120, the library's best from there (uncapped prove_chain stalls at 120;
  from 855 it stalls at 820).

What is controlled evidence and what is one function:

One function. The step scores are each measured with the others in place (the combination table: `d,p,x` all on 0,
`p,x` 15, `d,x` 105, `x` alone 120, none 855). The rules were proved by chaining them with `decomprepair run` from the
855 source to the exact match (decomp-repair #4408). The compiler reasons are hypotheses read from the target's
code, not from the compiler's source.
