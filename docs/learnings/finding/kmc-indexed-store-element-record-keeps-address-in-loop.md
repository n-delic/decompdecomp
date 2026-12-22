---
title: An indexed store into an extern array keeps its address inside the store when the element is a one-member record
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 86-instruction N64 function loops over timed entries with a call in the loop and collects the ones it updates:
`D[count++] = entry;` into `extern void *D[];`. The target stores with `lui $at, %hi(D); addu $at, $at, $v1;
sw $s0, %lo(D)($at)`. Every candidate had `lui $s6; addiu $s6, %lo(D)` hoisted before the loop, one more saved register
and `sw $s0, 0($v1)`.

The loop dump shows the cause: expand gives the plain subscript a pseudo holding `symbol_ref D`, and loop.c moves it out.

The source change, and the measured result before and after (scores, the judge used):

`typedef struct { void *m; } Slot; extern Slot D[];` with `D[count++].m = entry;`: 962 -> 0 (the app's judge).
decomp-repair rule `indexed_store_element_record` (#4739).

Failed experiments that would otherwise be repeated:

All 962, unchanged: integer or byte address arithmetic, `extern void *D[200];`, a row of a two-dimensional array,
inline helpers for the push or the element, and a record cast on the plain array
(`((Slot *) D)[count++].m`): the declaration has to change. A list record holding both the array and the count: 1788.
`do { } while (0)` around the store: 1207.

What is controlled evidence and what is one function:

One function.
