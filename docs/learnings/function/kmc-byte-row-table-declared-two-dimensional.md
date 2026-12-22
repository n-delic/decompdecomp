---
title: a byte table read at a global row and a parameter column is a declared u8 T[][K], not a cast (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 75-instruction N64 text helper (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project default) that tests one
byte of a table at a row taken from a global `s16` and a column taken from a parameter. The target loads the row,
then the table's address, and adds the base before the column:

    lh    $v1, %lo(G)($v1)
    lui   $a0, %hi(T)
    addiu $a0, $a0, %lo(T)
    sll / addu / sll          # G * 10
    addu  $v0, $v0, $a0       # row + base
    addu  $v0, $v0, $s0       # + column
    lbu   $v0, ($v0)

The saved best (a search result) had `extern char T[];`, a pointer local `__base_T = T;` set at the top and
`temp = (G * 0xA) + arg2; ... *(u8 *)(temp + __base_T)`: the `la` hoisted to the entry and the last two `addu`s with
their operands' registers exchanged (130).

The source change, and the measured result before and after (scores, the judge used):

`extern u8 T[][10];` and the read `T[G][arg2]`, the two staging locals dropped, nothing else changed: 130 -> 0 (the
app's judge through `fast_judge.py`, then the app's `compile_and_diff`). The submitted source also has the `if`
written with the nonzero arm first instead of the saved best's `do { } while (0)` fence; both forms are 0.

Failed experiments that would otherwise be repeated:

Every body-only spelling with the declaration left `extern char T[];` scores 485, and the base folds into the load
(`lbu $v0, %lo(T)($v0)`, no `la`): `((u8 (*)[10]) T)[G][arg2]`, `(*(u8 (*)[][10]) T)[G][arg2]`,
`(*(u8 (*)[][10]) &T)[G][arg2]` and `(*(u8 (*)[10]) &T[G * 10])[arg2]`. The cast through the kept base local,
`((u8 (*)[10]) __base_T)[G][arg2]`, scores 160. Only a declared array of rows gives the ARRAY_REF that adds the base
before the column.

What is controlled evidence and what is one function:

Controlled on one function: each spelling above differs from the exact source in the one read (and the declaration),
judged by the app's own judge. The same rule (a cast is not the declared array) was found for SN GCC 2.7.2 in
[constant-record-element-needs-declared-array](../finding/constant-record-element-needs-declared-array.md) and for a
single-index byte table in repair request 1797895724-7669. The library has no repair that retypes the extern with the
stride the body shows (`byte_sum_row_array_index` writes the cast, 485 here); requested as 1797902229-c42e.
