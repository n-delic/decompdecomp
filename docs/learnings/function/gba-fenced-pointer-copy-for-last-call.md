---
title: A second fenced copy of a resolved GBA object pointer for its last call
kind: function
compiler: old_agbcc
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 59-instruction object destructor,
old_agbcc. The target keeps the resolved object pointer in one register for every field use, a second copy made
right after the resolve for the last call only, and the handle in a third. Exact only with
`-mthumb-interwork -O2 -fno-rerun-cse-after-loop` (a per-function setting).

The source change, and the measured result before and after (scores, the judge used): the app's judge. m2c best
1240; `prove_chain --families all` 55. Typed rewrite with the handle resolved in the `u32` parameter: a plain copy
for the last call 860 (the copy is dropped), `do { obj = (Obj *)arg0; } while (0);` 40 (registers only), then the
flag 10, plus a never-true `if (arg0 & 0x10000) arg0 = 0;` after the handle load and `do { f(h); } while (0);`
around the middle call, 0.

Failed experiments that would otherwise be repeated: `agbcc` (320 and worse), `-O1` (30 at best), `-fno-gcse` and
`-fno-cse-follow-jumps` (no change), a dead `arg0 = 0;` after the last call (drops the copy). At the default flags
`prove_chain --families all` on the 40 finds no better child. That the flag matters because the second cse pass
otherwise rewrites the field uses to the copy was read from the `-da` dumps.

What is controlled evidence and what is one function: all of it is one function. The `& 0x10000` test and both
`do {} while (0)` are scaffolding.
