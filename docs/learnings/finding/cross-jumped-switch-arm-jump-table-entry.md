---
title: a jump table entry into another arm's nested tail is a missing case that cross-jumping merged (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-22
---

An N64 racing game's effect state machine, 224 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`.
A switch on a state byte scored 1: every instruction exact, only one linked jump table entry differed. The target sent
value 2 to the middle of the function, to the run of four reset stores that ends two other arms inside nested `else`
blocks; our source had no `case 2:`, so the entry went to the default.

The source change (1 -> 0, app judge-worker, confirmed by `suggest`): write `case 2:` with its own copy of those four
stores and `break;`, in value order. The compiler cross-jumps the copy away and points the table at the run it kept. A
matched function of the same shape in the game has the arm written out.

So when only a jump table differs and an entry points at a shared tail, write the arm in full rather than looking for a
label to move. The library did not offer it: `jump_table_tail_cases` wants two or more values at the address and a
one-statement tail at the switch's own depth, and the linked-label families only move labels that exist.

One function; the cross-jumping explanation is read from the output, not traced in the compiler.
