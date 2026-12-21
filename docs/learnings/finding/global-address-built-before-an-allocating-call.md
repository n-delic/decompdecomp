---
title: a call stored to a global through a cast builds the address before the call
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 record table's allocator: `D = alloc(n * size)`, then a loop over the records. The target has the global's
`lui s0` before the `jal`, held in a saved register, and `sw v0,%lo(D)(s0)` after it.

The source change, and the measured result before and after (scores, the judge used):

`D = (T *) alloc(..); p = D;` where the cast converts between two pointer types, and the callee of the loop declared
`void`. 645 -> 0, the exact judge. Neither edit moves the score alone.

Failed experiments that would otherwise be repeated:

`p = alloc(..); D = p;` in any order, and the store through `*(T **) &D` with a word-returning loop callee: 645.

What is controlled evidence and what is one function:

One function. decomp-repair rule `alloc_result_stored_through_cast` does the store; `discarded_result_void` does the
prototype.
