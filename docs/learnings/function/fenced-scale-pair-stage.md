---
title: Two products by one factor want the factor in a local and the first product inside the subtraction's fence
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 35-instruction N64 double-precision update in a bowling game: two fields advanced by constants, then under a
threshold test `X = -(G * X); flag = other; Y = C - G * (a - b);` with one global factor `G` read for both
products. The target uses only even FP registers, so the profile is SN 2.8.1 with `-mfp32` (the function had
`-mfp64`: 250 -> 85 for the saved best by the profile alone).

The source change, and the measured result before and after (scores, the judge used):

From the saved best (m2c's `d = a - b;` then a fence holding both products), judged with fast_judge under `-mfp32`:

```c
k = G;
do { a -= b; d = X * k; } while (0);
a *= k;
flag = other;
X = -d;
Y = C - a;
```

85 -> 0 in one step; exact in the app (applied with `suggest`, per function). Each part, measured alone or in pairs:
- factor in a local `k` loaded before the fence: needed so the `ldc1` of `G` precedes `sub.d` (without it 85/105);
- `X * k` (field first) gives `mul.d $f0, $f0, $f2`; `k * X` swaps the operands (85, 305);
- `a -= b; a *= k` keeps the second product in `a`'s global pseudo (`$f4`); a fresh block-local `d` is tied by
  local-alloc to the factor's register (20, 80);
- with the fence ending after the subtraction only, the two `mul.d` come out swapped (10). The insn after a loop
  note gets dependencies on everything before and acts as a barrier for what follows (hypothesis from the sched
  dump's LOG_LINKS: the field load after the fence was a dependency of the unrelated second `mul.d`), so ending
  the fence after the first product orders the products as the target does (0).

decomp-repair family `fenced_scale_pair_stage` emits the whole combination as one child.

Failed experiments that would otherwise be repeated:

prove_chain `--families all` on the saved best: 390 children, none below 85. Grids over statement order with one or
two fences (about 2,000 compiles) stayed at 10 while the first product stayed outside the fence. `-(k * X)`,
`X * -k`, `X *= k; X = -X;` and computing the product through `delta` with the factor global were all worse.

What is controlled evidence and what is one function:

One function. The scheduling barrier explanation is a hypothesis read from the dumps, not from SN's source.
