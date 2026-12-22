---
title: A menu text drawer: an s16 accumulator summed as an int, and a sentinel row walk read through the global (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 138-instruction N64 menu text drawer (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`). A counted loop formats a
save-slot name with `sprintfFormat` and draws it at a y that steps by a global; a second loop walks one row of a
word table (`0x18`-byte rows, the row picked by a page global) up to its zero entry and steps y by a call's `s16`
result. The permuter's saved best stood at 2080: m2c's byte-offset walk with the page global hoisted into a temp,
`s16 y`, and the sprintf address as `(a * 0x2300) + (SYM + 0x5A0) + (b * 0x5DC) + 2`.

Target idioms that named the fixes: the address sum adds `a * 0x2300` to the symbol before the second product;
the walk reloads the page global after every call and reuses the exit test's load at the loop head (the copied exit
test of a `for`); y is extended only at the call (`sll $a1, $s2, 16; sra $a1, $a1, 16`) while the call result is
sign-extended before the add (`sll $v0, $v0, 16; ..; sra $v0, $v0, 16; addu $s2, $s2, $v0`): an int sum.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (fast_judge), confirmed by the app's `compile_and_diff` (matched).

| step | edit | alone from 2080 | chained |
| :-- | :-- | --: | --: |
| 1 | the sum regrouped left to right: `a * 0x2300 + SYM + 0x5A0 + b * 0x5DC + 2` (decomp-repair `reassociate`) | 990 | 990 |
| 2 | the walk as `for (i = 0; T[G][i] != 0; i++)` with `extern s32 T[][6]`, every read through the global | 1470 | 350 |
| 3 | `s16 y` as `s32 y`, passed as `(s16)y` to the unprototyped callee (or plain with its `(s16, s16, s32)` prototype) | - | 0 |

Step 3 alone on step 1+2's source with the unprototyped callee and no cast: 645 (the call loses its conversion).
The first loop needs `if (n > 0) do { } while` (the permuter's best had it): as a `for`, the frame is 8 bytes larger
(1104 -> 0 with the do-while in a clean rewrite).

Failed experiments that would otherwise be repeated:

- Keeping m2c's guard and do/while with the reads rewritten to the record element and the offset stepped by 1: 265.
  The `for` (GCC's copied exit test) is part of the fix.
- The row read as `((s32 (*)[6])T)[G][i]` on `extern char T[]`: 30, six `addu` operand-order rows (the target adds
  the offset to `row + base`). A declared `s32 T[][6]` or an anonymous record cast
  `((struct { s32 p[0x18 / 4]; } *)T)[G].p[i]` gives 0.
- The sum with only its operands moved (`(SYM + 0x5A0) + (a * 0x2300) + ...`): 2080; with the tail grouped
  `(a * 0x2300) + (SYM + 0x5A0 + (b * 0x5DC) + 2)`: 2410. Only removing the parentheses around `SYM + 0x5A0` helps.

What is controlled evidence and what is one function:

One function; each row is a controlled single edit measured against the same source. The repairs: step 1 is the
library's `reassociate` (prove_chain `--families all` missed it in its first round, `--families reassociate` takes
it); step 3 is the JSON rule `narrow_accumulator_widened_cast_args` (decomp-repair #4306); step 2 is on the repair
list (1797934530-3fa0, an extension of the sentinel row-walk request f41b).
