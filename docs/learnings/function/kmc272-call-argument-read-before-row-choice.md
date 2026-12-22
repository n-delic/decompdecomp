---
title: A call argument read before the branch that picks another argument's row (KMC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
families: halfword_local_widened_cast_assign, branch_call_argument_local_before_if, row_select_pointer_step
---

What the function (or case) looked like and the exact compiler and flags:

A 171-instruction slot setup in an N64 racing game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`: an `s16`
parameter indexing a 0xE8-byte record (an `s32` id at 0, `s32 parts[4]` at 4, `s32 slots[4]` at 0xD8), three
`s16`-counter loops of calls, and `setSlotEntryValue(parts[0], T[row[arg1]], -1)` where `row` is a 21-byte row of a
table chosen by a mode byte (`row 0`, or `row arg0 + 1` in one mode). The callees are unprototyped, as in the
matched twin that reads the same record; an `s32` member passed as `(s16)` is read `lh +2`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge-worker (`fast_judge`), confirmed by `compile_and_diff`:
- m2c's byte-offset draft 4280; the record typed and the loops written as `for (i = 0; i < 4; i++)` on `s16 i`: 1990.
- The first argument the target loads right before the mode test's `bne` (`lh $a0, %lo(..)`, then `bne`): its read
  held in a local set before the `if`: 220 alone. The row chosen as `row = (s8 *) D; if (..) { row += (arg0 + 1) * 21; }`
  instead of `D[arg0 + 1]`: 1780 alone (the subscript folds the `+ 1` into the address; the step keeps `addiu 1` before
  the product). Together 700 with an `s16` local, 0 with an `s32` local (`slot = (s16) parts[0];`): an `s16` local
  set before the branch is loaded `lw` and extended there, a word local with the cast lets combine narrow it to `lh +2`.
- decomp-repair rules `branch_call_argument_local_before_if` and `row_select_pointer_step` take 1990 -> 220 -> 0 (or
  1780 -> 0), and `halfword_local_widened_cast_assign` takes the `s16`-local state 700 -> 0.

Failed experiments that would otherwise be repeated:

- The row choice as a conditional inside the call's argument: 2140.
- `slot` as `s16`, or as `((s16 *) &parts[0])[1]`: 700 and 1018.
- The 2-D subscript with the hoisted `s32` local: 220 (the folded `+ 1` remains).

What is controlled evidence and what is one function:

One function. The library's chain (`prove_chain --families all`) stalled at 1190 from the 1990 state and at 350 from
the 700 state before the three rules; from m2c's draft it descends 4280 -> 1340 in nine steps at a 2500-variant cap.
