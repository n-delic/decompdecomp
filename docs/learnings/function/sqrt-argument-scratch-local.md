---
title: sqrt argument scratch local
kind: function
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 378-instruction N64 colour interpolation (three vertex colours weighted by angles from five `sqrtf` calls, tinted, turned
to grey and written as two RDP words). SN64 GCC 2.8.1, `-O2 -mfp32` (the function's own `-mfp64` profile never got below
7616; the target uses even FP registers only).

The source change, and the measured result before and after (scores, the judge used):

App judge (fast_judge, then compiler_experiments and suggest): 2756 (saved C under -mfp32) -> 2605 natural vertex
colour loads -> 576 with library families (row_pointer_inline, compound_operand_split: the tint row read inline after a
channel's linear sum, local_store_group_swap, local_weight_ladder, float_local_merge: `cos1` reused for red) -> 450
natural load order -> 25 (split_read_modify_write merged `g = E; g *= T;`, independent_statement_swap). The last five
rows were the green channel's `+ c0` add and multiply in `$f4` (tied to the partial sum by local-alloc) where the
target has `$f12`. Exact: one scratch float holds every `sqrtf` argument (`d = SUM; len = sqrtf(d);`) and later the
green value (`d = (SUM); d = d * T; d /= 255.0;`), with blue's multiply split (`b = (SUM); b *= (T);`). The scratch is
global (set in many blocks) and prefers `$f12`, the argument register. decomp-repair `call_argument_scratch_local`
emits the combination as one child (25 -> 0).

Failed experiments that would otherwise be repeated:

Reusing other dead locals (`sin1`, `sin2`, `t`, `lenl`, `len1`, `len2`, `cos2`, `grey`) for the green sum or partial sum;
seeding a term into `g` first; `do { } while (0)` around parts of green; declaration and statement-order hill climbs;
`-f` flag sweeps. A `do { ri = grey; } while (0)` fence stays in the match (without it the grey truncation moves after
the 2^31 constant load: 85).

What is controlled evidence and what is one function:

One function. The register-preference mechanism (global pseudo copied into an argument register prefers it) is from
global.c, not a controlled test.
