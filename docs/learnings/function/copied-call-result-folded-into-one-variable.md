---
title: copied call result folded into one variable
kind: function
compiler: IDO 7.1 -O2 -mips2
evidence: observation
date: 2026-12-07
---

An N64 switch with two arms, each `temp_v0 = f(..); var_s1 = temp_v0; if (temp_v0 != 0) { g(temp_v0, ..); }` and `return var_s1;`, IDO 7.1 -O2 -mips2 -G 0. The target keeps the result in one saved register; the two-local source adds `move $s0, $v0` (105).

`var_s1 = f(..); if (var_s1 != 0) { g(var_s1, ..); }` in both arms: 105 -> 0. New family `copied_result_fold` (one site at a time and every site at once; the copy local's declaration goes when unused). Folding one arm alone scored 105 and 205, so the all-sites child is the one that matches.

A read of the copy after the block, a write to the kept variable inside the region, or two different types stop the fold.

One function, verified exact.
