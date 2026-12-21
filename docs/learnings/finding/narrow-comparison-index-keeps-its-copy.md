---
title: a comparison result kept in a narrow local keeps its copy
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

Two N64 constructors that pick a creation function from a two-entry table by `x == 1`. The target has
`xori v0,v0,1; sltiu v0,v0,1; addu a0,v0,zero`; ours set the index register directly with `sltiu a0,v0,1`.

The source change, and the measured result before and after (scores, the judge used):

`s32 k;` to `s16 k;` for the local that takes the comparison and then indexes the table. 105 -> 0 in both, the exact
judge. `u8`, `s8` and `u16` give the same code. No extension follows, since the value is known to be 0 or 1.

Failed experiments that would otherwise be repeated:

About 15 forms with a word local: respelled comparisons, an inline helper returning `s32`, the table call in an inline
helper with a narrow parameter, an `s16` temporary copied to the word local (105 or 100, or worse).

What is controlled evidence and what is one function:

Two functions of one game. decomp-repair rule `comparison_index_narrow_local`.
