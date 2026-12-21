---
title: A three-factor float scale stored into a local: the product written back in both arms of a sign guard (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 60-instruction N64 sound command, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile): it finds a
sound id in a twelve-entry `s16` table (or takes a free slot), then pushes the id and a volume,
`(s32) (((f32) G / 40.0f) * 32760.0f * scale)` with `G` a signed byte global and `scale` the float parameter (it
arrives in `$a1`, the first parameter being an integer, and lives in `$f4`). m2c's draft scored 40, float registers only.
The target loads 40.0 into `$f0`, converts into `$f2`, `div.s $f0, $f2, $f0` (quotient in the divisor's register),
loads 32760.0 into `$f2`, `mul.s $f2, $f0, $f2` (product in the constant's register), `mul.s $f2, $f2, $f4` and
`trunc.w.s $f0, $f2`. The same scale as a `return` is in kmc-float-scale-divisor-and-product-ties.md, where the
three-factor return matched with no guard.

Why (local-alloc.c `combine_regs`, read in the source): an insn's output is tied to the first input that dies there,
unless that input's pseudo is not local to the block (no quantity) or the output already has one. The divisor written
into the quotient's variable ties the quotient to 40.0's register. The first product goes into the constant's register
only if the quotient can't take it, and the last product into the first product's.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (`fast_judge.py`, then `compile_and_diff`: matched).
- Draft, `v = (s32) (((f32) G / 40.0f) * 32760.0f * scale);`: 40.
- `t = 40.0f; t = (f32) G / t; scale *= t * 32760.0f; v = (s32) scale;`: 15 (the two products on the wrong registers).
- The rule's return-form chain written as an assignment (`q = 40.0f; q = G / q; k = 32760.0f; q = q * k; k = q * scale;
  v = (s32) k;`): 10.
- Matched (0):
  ```c
  t = 40.0f; t = (f32) G / t;
  b = t * 32760.0f;
  if (b < 0.0f) { b = b * scale; } else { b = b * scale; }
  v = (s32) b;
  ```
  The guard's arms are identical, so jump2 deletes the branch after allocation. decomp-repair rule
  `float_scale_divisor_result_guard`, its fifth site (RetroReversing/decomp-repair#4023), writes this from the draft.

The guard is scaffolding (an identical-arm `if`); no guardless spelling better than 10 was found.

Failed experiments that would otherwise be repeated:

- `b = 32760.0f; b = t * b; b = b * scale;` and the same with `b` in place (`b *= t`): 40 to 45, every tie right but
  `$f0` and `$f2` exchanged throughout (the product local outranks the quotient in local-alloc).
- The guard on the quotient instead (`if (t < 0.0f) { b = t * K; } else { ... }`): 45, the same exchange.
- The guard with the final conversion in each arm (`v = (s32) (b * scale)` per arm): 15.
- `scale *= 32760.0f * t`, `32760.0f * t * scale`, `t = 32760.0f * t; scale *= t;`, `factor = scaled * factor;
  scaled = factor * scale;`: 15 to 35.
- `prove_chain.py --families all`: none of 400 children improved on 40 (the rule's return-form sites don't read an
  assignment).

What is controlled evidence and what is one function:

One function. The tie rule is read from the compiler source; that the guard works by making the product a global
pseudo is a hypothesis consistent with the measured registers, not traced in `-dl` dumps of the matched source.
