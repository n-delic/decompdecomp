---
title: agbcc register-only near misses: existing repairs rarely move them
kind: experiment
compiler: agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

170 open Thumb functions of one GBA game with a saved score of 500 or less, each saved C rejudged with agbcc
(`-mthumb-interwork -O2`) on a scratch copy of the project. 19 differ only in which registers the instructions name.

The source change, and the measured result before and after (scores, the judge used):

Teaching the diagnosis ARM's register names (it only read `$s0`) took register-only recognitions from 0 to 19,
near-register lanes from 0 to 16 and functions with any allocation lane from 34 to 68. The lanes proposed 169
candidates over those 68 functions: none lowered a score, and each was already in the unbounded draft-repair pool,
so for an unbounded search the fix changes priority, not reach.

Failed experiments that would otherwise be repeated:

The first 400 candidates (per ordering) of each of the 19 register-only functions' draft-repair pool: 17 had no
improving candidate at all. The two that did went 50 to 40 (`address_taken_local`, `m2c_value_temporaries_readback`)
and 90 to 35 (`run_weight_scope`); ranking with ARM registers put the first improvement at the same position (28th,
84th). None of the register maps formed a clean cycle. Reordering the existing families is not enough here: these
swaps need new rewrites. The random permuter was not part of this measurement.

What is controlled evidence and what is one function:

An observation on one game. The recognition itself is controlled (tests/test_register_names.py, every processor).
