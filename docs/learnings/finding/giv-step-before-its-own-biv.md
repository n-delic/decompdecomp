---
title: giv step before its own biv
kind: finding
compiler: SN GCC 2.8.1 -G0 -mips3 -O2 -mfp64
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 301-instruction N64 glyph-table builder, SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.
Two `while (1) { if (i < N) { g = table + i; ...8 halfword stores...; } else break; }` loops with a second induction
`right += 0x200`. The target's loop end is `addiu ptr,16; addiu right,0x200; j; addiu i,1` (i++ in the delay slot).

The source change, and the measured result before and after (scores, the judge used):

loop.c inserts a reduced giv's step just before the increment insn of the biv it is a giv of (the `-dL` dump:
"giv at 137 reduced", step 1245 placed before biv insn 170). With `g` a giv of `i`, the step always lands right
before `i++`: `i++; right += 0x200;` gives ptr, i, right (the delay slot takes right: 40); `right += 0x200; i++;`
gives right, ptr, i and sched1 hoists right's step among the stores (540). Indexing the pointer by a counter of its
own, `k`, stepped first (`g = table + k; ... k++; right += 0x200; i++;`, `k = 0;` beside `i = 0;`) puts the
pointer step where `k++` was; `k` is eliminated after reduction and costs nothing. Each loop 40 -> 20 -> 0 (app
judge). decomp-repair `loop_pointer_index_split`.

Failed experiments that would otherwise be repeated:

An explicit pointer biv (`g++`) made loop.c reduce a second address giv (`g + 0xe`): 1480. A byte-offset biv
(`(u8 *)base + off`, `off += 16`) was not reduced: 1560. `do { } while (0)` fences on the steps only swapped
registers (110-160).

What is controlled evidence and what is one function:

One function, both loops; `prove_chain --families loop_pointer_index_split` from the 40 best reaches 0 in one step.
