---
title: A parameter zeroed at the end keeps the early register over its copy (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 50-instruction GBA thumb function
(old_agbcc, `-mthumb-interwork -O2`). The parameter is used for a call and a callback store, and a copy of it made at
the top (`Obj *self = obj;`) is used for a second callback store after a timer branch. The target keeps the parameter
in r4 and the copy in r5; ours had them swapped (score 10, two register rows).

The source change, and the measured result before and after (scores, the judge used): `obj = 0;` as the last statement of
the void function, app judge 10 -> 0 (also on the saved m2c best unchanged otherwise). The store is dead. Hypothesis
(not checked in the compiler source): cse makes the copy canonical because it lives longer than the parameter; a later
assignment to the parameter lets the parameter outlive it, so the early uses stay on the parameter's pseudo.
decomp-repair rule `copied_parameter_zeroed_at_end` (PR 4913) offers it.

Failed experiments that would otherwise be repeated: swapping which name the early and late uses take, a `u32` or
`(void *)(u32)` copy, a chained copy, a `do {} while (0)` around the copy, `arg0 = arg0;`, `(void)arg0;` (all 10).

What is controlled evidence and what is one function: the scores are controlled; one function.
