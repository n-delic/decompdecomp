---
title: A parameter mask in the entry block: stage the inner call, then mask in place
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 37-instruction wrapper in an N64 game that forwards seven arguments to another function, one of them
`(arg1 & 0xFFFF) | 0x10000` and the last another call's result plus 4. KMC gcc 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`
(the profile of all ten matched neighbours; the function's own `-O2` without `-g` scored 220 at best). The target
copies `$a1` to `$s1` and masks it in place (`andi $s1,$s1,0xffff`) in the entry block, before the inner `jal`;
m2c's one-line call put the `andi` after it (60, two reordered rows).

The source change, and the measured result before and after (scores, the judge used):

`func(arg0, (arg1 & 0xFFFF) | 0x10000, ..., g(arg6) + 4);` became
`s32 r = g(arg6) + 4; arg1 &= 0xFFFF; func(arg0, arg1 | 0x10000, ..., r);`: 60 -> 0 (fast_judge, then the app's
`compiler_experiments` trial, applied with `suggest`). decomp-repair `call_result_param_mask` (RetroReversing/decomp-repair#2629) emits it.

Failed experiments that would otherwise be repeated:

- Staging the inner call alone (`r = g(arg6) + 4;` or `r = g(arg6);` with `r + 4`): 60, unchanged.
- `arg1 &= 0xFFFF;` before the inner call: 365 (combine folds the copy into one `andi $sN,$a1`).
- A `u16`/`s16` parameter, `(u16)arg1`, a `u16 t = arg1;` local, K&R definitions, `do { } while (0)` fences: 255-860.
- prove_chain `--families all` under `-O2 -g` from the draft: no child improved on 60.

What is controlled evidence and what is one function:

One function. Why the mask after the call keeps the copy apart is a hypothesis (the call ends combine's reach).
