---
title: shared loop counter outranks inner counter
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1
evidence: verified
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 384-instruction N64 set-up routine (SN GCC 2.7.2, `-G0 -mips3 -O1`) with three sequential loops after a grid loop:
a loop over 22 records, a loop over 22 records with a nested loop per record, and a loop over 80 entries. Saved best 55:
every differing row was the middle loop's outer counter in `$s3` and its nested counter in `$s2`; the target has them
the other way round.

`passes.py` showed why: global-alloc orders pseudos by `floor_log2(refs) * refs / live insns`, references weighted by
loop depth. The nested counter (11 refs over 50 insns, 0.660) outranked the outer one (9 refs over 69, 0.391) and took
the first free saved register, `$s2`.

The source change, and the measured result before and after (scores, the judge used):

One `s16` counter for the three sequential loops (the first record loop, the middle loop's outer counter and the
80-entry loop); the nested counter keeps its own variable. m2c had written the last loop's counter as an `s32` read
only through halfword masks (`t = i << 0x10; u = t >> 0xC;`, `(i & 0xFFFF) != 0x50`); as the `s16` it is
`u = i << 4` (shape-identical `sll 16; sra 12`) and `(u16) i != 0x50` (the same `andi`). Merging only the middle and
last loops: 19 refs over 116 insns, 0.655, one live instruction short of 0.660 (score 90, same code, registers still
swapped). Merging all three: the pseudo outranks the nested counter and gets `$s2`. Score 55 -> 0 (fast_judge, then
the app's `compile_and_diff`: matched).

Failed experiments that would otherwise be repeated:

- Reusing the first loop's counter for the middle outer counter alone: 115 (an earlier agent's note).
- Sharing the middle outer counter with the last loop while keeping it `s32` (`(s16)` casts): the allocation becomes
  the target's, but combine then folds the `t = i + 1; i = t;` step into an in-place `addiu` (315); with an `s16`
  temporary, `i = (s16)(i + 1)` keeps the extension in the counter (115).
- Rewriting the middle loops as `for` loops: 725 (the address of the nested loop's bound is hoisted differently).
- Declaration order of the two counters, `register` keyword: no change.

What is controlled evidence and what is one function:

One function. The rule (more references on one pseudo raise its global-alloc rank; sequential loops reusing one
counter is the plain-C way to get them) is how GCC 2.7.2's `global.c` ranks allocnos. decomp-repair's
`loop_counter_chain` family proposes it: halfword-masked word counters narrowed to `s16`, m2c's `t = i + 1; i = t;`
steps counted, and a chain of non-overlapping loop counters merged from each starting counter (the existing
`loop_counter_unify` gives up when a nested counter overlaps). On this function's saved best it produces the exact
source as one of its children.
