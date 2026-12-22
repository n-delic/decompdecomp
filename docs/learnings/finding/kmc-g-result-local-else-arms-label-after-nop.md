---
title: Under -g a result local assigned in else arms moves the epilogue label past the hazard nop
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 45-instruction N64 range evaluator (KMC GCC 2.7.2): `if (a != b) { t = ..; if (k < t) { ..; return f(..); } }
return 0.0f;`. The function's profile lacked `-g`, which the target needs (`mfc1; nop`, `mtc1; nop`). Under `-g` one
row remained: the call arm's `j` landed after `mtc1 $zero,$f0; nop` in the target and on the `nop` in ours.

The source change, and the measured result before and after (scores, the judge used):

Each fall-through path as an `else` arm assigning a local returned once (`join_result = 0.0f;` in both `else`s,
`return join_result;`; the call arm may keep its `return f(..);`): 150 -> 0 with `-g` added (370 without it), judged
by the app. decomp-repair `return_constant_else_join_result` proposes it. Hypothesis (not checked in GAS's source):
the label then follows the closing line note, so GAS emits the pending `nop` before the label.

Failed experiments that would otherwise be repeated:

All 150: guard return for the outer test aside (450), `else` on the outer `if` only or with `return 0.0f;` in the
arms, `goto end;` shapes, a result local set only before the final return, empty statements after it.
`f32 ret = 0.0f;` at the top: 1055. Only the outer `else` assigning: 625.

What is controlled evidence and what is one function:

One function.
