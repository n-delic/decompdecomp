---
title: A masked MIPS shift count is an extra andi
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 785-instruction per-frame update routine of an N64 game, SN GCC 2.7.2
(`sn-n64-272-0001`, `-G0 -mips3 -O2 -mgas -meb -mhard-float`), at 105 with
two differing rows: the candidate had `andi $a0, $s1, 0x1f` before the
`sllv`, and the `sllv` read `$a0` where the target reads `$s1`. The source
built a mask from a health-like halfword, `(2U << ((u32)i & 31U)) - 1U` with
`i = (6 - h) * 2`. An earlier agent had kept `& 31U` on purpose (a count of 32
or more is undefined in C, and the mask "models the hardware").

The source change, and the measured result before and after (scores, the judge used):

`(2U << ((u32)i & 31U)) - 1U` -> `(2U << (u32)i) - 1U`: 105 -> 0 in
`fast_judge.py` and in the app's `compile_and_diff` (matched). The compiler
does not drop a `& 31` on a variable count: `sllv` reads only the low five
bits, but GCC 2.7.2's combine has no rule folding the `and` into the shift's
count operand, so the mask stays one instruction into a fresh register. The
original C had no mask; on MIPS the two programs compute the same value.

decomp-repair `shift_count_mask_drop` (RetroReversing/decomp-repair#3055)
offers the unmasked count for every `<<`/`>>` whose parenthesised count is
`E & 31` (or `0x1f`, with or without `U`), MIPS only.

Failed experiments that would otherwise be repeated:

None on this step: the earlier agent's notes list the edits that took the
function from 1070 to 105 (literal timer resets, the record views, the frame
size, the RNG cursor commits); this was the only row left.

What is controlled evidence and what is one function:

One function. The `andi` before a variable shift is the general shape: any
masked count on MIPS GCC costs it, so a near-match whose only extra row is
`andi rX, rY, 0x1f` feeding `sllv`/`srlv`/`srav` wants the mask removed.
