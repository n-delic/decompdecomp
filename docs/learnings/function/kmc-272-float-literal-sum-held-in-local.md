---
title: A float literal sum added at run time is a literal held in a local, assigned after the leading guard (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 190-instruction N64 per-slot scale update (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile,
unchanged): a leading guard that calls a reset routine and returns, a loop over 8 slots that finds the leading one by a
float distance, and a second loop that turns each slot's gap to the leader into a scale (`gap > 500 ? 1.32 :
gap * 0.32 / 500 + 1`, eased when a mode byte is 1) and blends it into the slot's scale (`s * 0.97 + v * 0.03`). The
target loads `0.32` once before the first loop (`lui; ori; mtc1 $ft3`) and in the `> 500` arm adds it to `1.0` at run
time (`add.s $fv1, $ft3, $ft0`). The saved best was m2c's draft with a phantom `s16` parameter, 8560.

The source change, and the measured result before and after (scores, the judge used):

Scores from the app's judge-worker (`fast_judge.py`), the last confirmed with `compile_and_diff` (byte-identical).

| step | score |
| :-- | --: |
| m2c's saved best | 8560 |
| typed rewrite: `void` with no parameter (the callers pass none), the three 0x8B4-byte row tables and the 0x2C8-byte distance table as records, `s16` counters in `for` loops, `best = -1` after the guard | 1360 |
| the compare written with the current slot first, `D[i].dist > D[best].dist` (target `c.lt.s $fv0, $fv1` after loading `D[i]` first) | 1165 |
| `0.32f` held in a local, `k = 0.32f;` right after the guard, read in both arms (`k + 1.0f`, `gap * k / 500.0f + 1.0f`) | 0 |

Written as literals, `0.32f + 1.0f` is folded to `1.32f` (`lui 0x3fa8; ori 0xf5c2`) and the target's run-time `add.s`
can't be reached. The local is the step; the compare order is `float_compare_direction_restore`'s.

Failed experiments that would otherwise be repeated:
- The local read only in the sum, the product keeping `0.32f` (645, or 825 with an initialiser): both uses read it.
- `f32 k = 0.32f;` as an initialiser at the declaration, above the guard (190, both uses): the assignment goes after the
  guard's `return`.
- The row tables as `extern u8 T[]` with `*(f32 *)(T + i * 0x8B4)` (1805) instead of records.
- `scale * 0.03f + s * 0.97f` (945): the blend keeps the target's operand order.
- From m2c's draft, dropping only its comma re-assignments of the incremented counter (`(v2 = i + 1, cond)`) is worse
  (8160 -> 8440); the whole loop as a `for` is the step (8160 -> 6535; repair request 1797983092-c5de).

What is controlled evidence and what is one function:

One function. decomp-repair #4723's rule `float_literal_sum_operand_local` takes the C just before the last step to 0
(1165 -> 0, judged), and from the typed rewrite (1360) `prove_chain` with it and `float_compare_direction_restore`
reaches 0 (1360 -> 195 -> 5 -> 0); on m2c's draft the rule alone gives 8560 -> 7780. Why GCC 2.7.2 keeps a sum of a
float local holding a constant and a literal unfolded (and why the assignment's place relative to the guard matters) was
not traced in the compiler's passes; it is observed here only.
