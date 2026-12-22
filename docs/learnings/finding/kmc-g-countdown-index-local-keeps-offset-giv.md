---
title: A countdown loop's index local (j = i - 1) keeps the offset giv under -g
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function of 75 instructions that walks a table of 0x4C-byte records and calls a callback in each matching one,
counting down from the live count in one arm and up from the free index in the other. `gcc-2.7.2-kmc -G0 -mips3 -mgp32
-mfp32 -O2 -g` (the profile of its matched neighbours). In the count-down arm the target steps only the byte offset
(`$s0`) and the counter, keeps the table's base in a saved register and adds them at the call (`addu $a0, $s0, $s2`).

The source change, and the measured result before and after (scores, the judge used):

With a typed record array and `for (i = count; i > 0; i--)`, the call argument spelled `&T[i - 1]` (also `T + i - 1`,
`&T[i] - 1`) makes the compiler step a second, pointer giv and scored 1820 (app's judge worker). Exact (0) spellings:
`j = i - 1;` at the loop head and `T[j].id`, `T[j].fn(T + j)`, or the argument as `(Rec *) ((char *) T + (i - 1) * 0x4C)`.
The up-counting arm is `for (i = n + 1; i < 32; i++)` with `T[i]` members. The frame needs 40 bytes of unused locals
(`s32 pad[10]`, 12 without it).

The library closes it from the `&T[i - 1]` form: `loop_body_table_base_local` (1832 -> 12), then `stack_gap_padding`
(12 -> 0). From the m2c draft's `char[]` externs walked by a stepped byte offset it does not (792 -> 450 in 400
judged variants).

Failed experiments that would otherwise be repeated:

`i = count - 1; i >= 0` with `T[i]` (1430: the loop test is `bltz`/`bgez`, not `blez`/`bgtz`).

What is controlled evidence and what is one function:

One function. Why the local changes the giv choice is a hypothesis (not read in loop.c).
