---
title: A table read whose addu keeps the sum in the base's register wants the offset first (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu text routine of 316 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It reads a word from a
table of 16-word rows, `table[page][index]`, with the table's address built in a register (`lui $a0; addiu $a0`)
rather than folded into the load's `%lo`. The target:

    lw    $v1, %lo(gMenuPage)($v1)
    lui   $a0, %hi(TABLE); addiu $a0, $a0, %lo(TABLE)
    lb    $v0, %lo(gColorIndex)($v0)
    sll   $v1, $v1, 6
    addu  $v1, $v1, $a0      # the sum in the row offset's register
    sll   $v0, $v0, 2
    addu  $v0, $v0, $v1
    lw    $a2, ($v0)

The saved best (10, those two `addu` rows only) went through an inline helper,
`((s32 *) (arg0 - (-(gMenuPage << 6))))[arg1]`, which gives `addu $a0, $a0, $v1`: the sum in the base's register.

The source change, and the measured result before and after (scores, the judge used):

Exchange the operands of the double-negated sum so the row offset comes first:
`((s32 *) ((gMenuPage << 6) - (-arg0)))[arg1]` with the parameter typed `s32`, or with it left `char *`,
`((gMenuPage << 6) - (-(s32) arg0))`. 10 -> 0 (the app's judge-worker, then the app's compile_and_diff: matched).
Hypothesis, not read in the source: combine folds `a - (-b)` to a plus whose first operand is the minuend, and the
result is tied to that first operand when it dies there.

decomp-repair rule `negated_offset_pointer_commute` writes the exchange. Its sites see only the function's own body, so
on a helper like this one it needs the rule engine to reach the helpers the function calls (repair list request
1797894105-a058).

Failed experiments that would otherwise be repeated:

- Plain spellings of the table read (`((s32 (*)[16]) T)[page][i]`, `(T + (page << 6))`, `((page << 6) + T)`,
  `((s32 *) T)[page * 16 + i]`), in the body: 530-635; the table address is folded into the load's `%lo`.
- The same spellings through the inline helper: 635-645; with the index as the helper's argument `gColorIndex` is
  loaded first, and with plain sums the base folds again.
- The parameter retyped to `s32` with the old operand order: 10 (unchanged).
- The double negation written in the body with the operands exchanged (`(page << 6) - (-(s32) T)`): 295 -> 270, not 0;
  the helper's parameter copy is part of the shape.
- `prove_chain --families all` on the saved best: 400 of 621 children judged, none better than 10.

What is controlled evidence and what is one function:

One function. The operand exchange is measured (10 -> 0, both parameter types); the combine explanation is a hypothesis.
