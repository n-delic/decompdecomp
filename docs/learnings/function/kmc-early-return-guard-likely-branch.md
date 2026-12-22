---
title: KMC GCC 2.7.2 early return guard gives bnel; the inverted if with the work inside gives bnez
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 13-instruction N64 leaf that steps a u16 counter in a record and restarts it at 1 when it reaches the record's
limit, returning 1 then and 0 otherwise. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. The target ends
`bnez $v0, end; move $v0, $zero; addiu $v0, $zero, 1; sh $v0, 2($a0); addiu $v0, $zero, 1; end: jr $ra; nop`.

The source change, and the measured result before and after (scores, the judge used):

`if (cnt < limit) { return 0; } count = 1; return 1;` gives `bnel` (200). `if (cnt >= limit) { count = 1; return 1; }
return 0;` is exact (0, app judge). Nothing else had to change: m2c's counter temporary may stay. The library's
`terminal_guard_layout` makes this child from the early-return form (`prove_chain.py`: 200 -> 0 in one step).

Failed experiments that would otherwise be repeated:

A `result` variable set to 0 before the `if` lands in `$a1` with a `move $v0, $a1` at the end (210), with or
without `-g`. `-g` alone changes nothing on the early-return form (200).

What is controlled evidence and what is one function:

One function.
