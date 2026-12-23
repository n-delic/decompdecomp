---
title: m2c's three-way compare ladder with gotos into sibling arms is a switch ((u32) v)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 171-instruction N64 part-drawing function: a loop over three entries in draw order, each arm testing a float
table and then pushing a node, pushing the combined node and drawing a part list. The target tests
`beq v,1; beqz v; beq v,2` with the arms laid out 0, 1, 2, and two of the arms share their call tail.

The saved m2c best (gotos into the sibling arms' labelled tails, carrier locals) scored 680 under `-g`, which is
the profile of its matched neighbours. Writing the three arms out in a `switch ((u32) sp170[i])` is exact, with
either the draft's `do`/`while` or a `for` loop, and with the draft's raw offsets or typed records. A matched
look-alike (two entries) was the start of the typed rewrite.

The `(u32)` is what matters: with an `s32` subject GCC writes the signed compare tree (`slti`) and scores 750;
`u32 order[3]` or a cast on the subject both give 0.

Rule `nested_ne_three_case_switch_gcc` (decomp-repair #4818) makes the switch from the ladder once the arms are
written out. Copying the cross-jumped tails back into the arms has no family yet (repair list 1797994519-00cf).
