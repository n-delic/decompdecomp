---
title: A float determinant leaf matches once m2c's temporaries are folded into the return (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 161-instruction N64 float leaf under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: the determinant of a
row-major 4x4 `f32` matrix by first-column cofactor expansion, `m[0]*C0 - m[4]*C1 + m[8]*C2 - m[12]*C3`, each
cofactor six triple products (`a*b*c + d*e*f + g*h*i - g*b*f - a*e*i - d*h*c`). Under `-mfp32` singles get only
the even FP registers, so the target keeps six fields in GPRs (`lw` once, `mtc1` before each use, each followed by
the assembler's `nop`) and spills two products to `0x4`/`0xC($sp)`. That `lw; mtc1` mix is the allocator's doing,
not integer-typed fields.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft kept every field in a `temp_*` local, the shared two-factor products in more of them (one built with
`*=`, one copied to `spC`) and returned one expression over them: 16285 plain, 11215 with the permuter's fences
(the app's judge, scoring version 2). Replacing each temporary by its definition at every read, nothing else
changed (still `void *arg0` and `M2C_FIELD(arg0, f32 *, K)`), judged 0. The same expression written by hand on
`f32 *m` with `m[K / 4]`, products left-associated and the terms in the order above, was also 0 at the first
compile, in the app as well (byte-identical, linked).

Failed experiments that would otherwise be repeated:

- The library's chain from the draft (`prove_chain.py --families all`, 400 judged) stops at 11250
  (`local_weight_ladder`, `store_run_order`); no module folds the temporaries (repair request 1797989779-5d7b).
- An earlier agent read the `lw; mtc1` fields as integer-typed and planned to load them as `s32`: not needed.

What is controlled evidence and what is one function:

One function, verified by the app's judge. That named float temporaries change which values get the even FP
registers is a reading of the outcome, not a dump comparison.
