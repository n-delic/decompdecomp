---
title: a do-while macro around a trailing discard call swaps two saved registers (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function looked like: an 84-instruction sound starter that bounds-checks an index, reads a table record into
saved registers, fills a stack record for one call and, when the record is rejected, makes a trailing call whose only
argument is the index. The last differing rows were registers alone: the index wanted `$s0` and the zero-extended
`u16` record id `$s1` (`andi` in a branch delay slot), and every plain spelling gave them the other way round.

The source change: the trailing call written as a report macro, `do { report(index); } while (0);`. The loop notes
weight the references inside it, so the index outranks the id in global allocation. 55 -> 0 (app judge, profile saved
with `-g`). A `do { } while (0)` around the earlier bounds check also scored 0; the macro form is the one a developer
would plausibly have written. Library `run_weight_scope` finds it from the typed rewrite.

Failed experiments that would otherwise be repeated (all stayed at 55 or were worse): nested or early-return layouts,
`int`/`u32` index, declaration order, comparison side, a typed parameter record for the stack array, stored-element
order, and a separate `u32` copy of the id (it merges into the load and drops the `andi`, 205).

One function; that the original had such a macro is an inference.
