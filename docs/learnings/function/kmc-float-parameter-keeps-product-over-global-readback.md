---
title: A float parameter scaled in place keeps the product's register; a global read back does not (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 74-instruction N64 entry updater (`advanceEntry(Rec *e, f32 step)`), `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`.
The float parameter arrives in `$a1`. The function tests it (`step < 0.0f`), then stores the scaled step to a global
and adds it to a field. The target moves the parameter to `$f2` (`mtc1 $a1, $f2`), loads the multiplier into `$f0`
and writes the product over the parameter: `lwc1 $f0, 0x14($s1); mul.s $f2, $f2, $f0`. The saved best had
`mtc1 $a1, $f0` and `lwc1 $f2, 0x14($s1)`: 3 register rows, score 15.

The source change, and the measured result before and after (scores, the judge used):

```c
D_800E1B2C = e->f14 * step;      /* 15 */
e->f10 += D_800E1B2C;
```
```c
step *= e->f14;                  /* 0 */
D_800E1B2C = step;
e->f10 += step;
```
`step = e->f14 * step;` with the same two lines after it is also 0. Judged with the app's judge (`fast_judge.py`,
then `compile_and_diff`: matched). With the product written into the parameter, the parameter's pseudo is the
multiply's output, so its register is the one the product needs; a product only stored to the global is another
pseudo, and the parameter's own life (entry to the multiply) takes `$f0` first (hypothesis about global.c's order,
not traced in the compiler source).

Failed experiments that would otherwise be repeated:

- `D_800E1B2C = step * e->f14;` (operands swapped): 20, the parameter still in `$f0`.
- `e->f10 += (D_800E1B2C = e->f14 * step);`: 15; the other order 20.
- A block-local `f32 d = e->f14 * step;` stored and added: 15; the other order 20.
- `e->f10 = e->f10 + D_800E1B2C;`: 15.
- Earlier agents: a local copy of the parameter, mask-init placement, `0.0f > step` (290 to 440 on older bests).

The library's 676 children on the saved best had none that improved on 15. decomp-repair rule
`float_mul_inplace_param` now has two sites for this shape (`G = expr * dst; x += G;` with `dst` not named again,
RetroReversing/decomp-repair#3998).

What is controlled evidence and what is one function:

One function. The rule's child is the matching source exactly; no controlled small program was compiled.
