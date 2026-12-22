---
title: IDO -O2 float leaf, register rows only: the parameter holds every step (55 -> 25 -> 0)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
families: dead_param_inplace_reuse, local_stepped_in_place
---

What the function (or case) looked like and the exact compiler and flags:
A 46-instruction N64 noise falloff: a random jitter scaled and added to the `f32` parameter, `fabs`, two early
returns, then `1 - 2 * (x - 0.5)`. It was listed under `-O1 -mips1`, but the target has `ldc1` and `bc1fl`, so it is
`-O2 -mips2`. There the machine draft (m2c) scored 55: eleven float-register rows, nothing else. The target loads the
parameter back into `$f14` after the call, copies the `fabs` result into `$f14` (`mov.s $f14, $f2`) and converts the
difference into `$f14` again (`cvt.d.s $f4, $f14; sub.d; cvt.s.d $f14`). One register that is loaded, copied into and
written back is one variable: the parameter.

The source change, and the measured result before and after (scores, the judge used):
`arg0 = fabs(noise * K + arg0);` in place of m2c's `f32` temporary, and `arg0 = arg0 - 0.5; return 1.0 - 2.0 * arg0;`
in place of one expression. App judge, function's own profile changed to the one above:

| Edit | Score |
| --- | --- |
| draft | 55 |
| the parameter in place of the temporary (`dead_param_inplace_reuse`) | 25 |
| the difference written back before the `return`, alone | 45 |
| both | 0 |

The second step is a new site of the rule `local_stepped_in_place` (RetroReversing/decomp-repair#4281). The two
families chained reach 0 from the draft.

Failed experiments that would otherwise be repeated:
Two statements for the sum (`arg0 += noise * K; arg0 = fabs(arg0);`) give `abs.s` where the target has `abs.d` (305).
Earlier attempts copied the parameter into another local, declared it or the temporary `register`, or swapped the
sum's operands: all stayed at 55 with the same rows, since each leaves the result in a variable of its own.

What is controlled evidence and what is one function:
One function, each edit judged alone and together. The register rule (IDO -O2 gives a source variable one register for
all its steps) is read from this target, not from the compiler's source.
