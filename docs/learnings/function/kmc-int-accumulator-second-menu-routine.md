---
title: A second menu routine confirms the int accumulator and the indexed word list, the same three edits in the same order (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: parameter_copy_drop, narrow_widening
---

What the function (or case) looked like and the exact compiler and flags:

A 122-instruction menu routine in an N64 racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's
profile), the larger sibling of the one in
[kmc-int-accumulator-and-indexed-word-list.md](kmc-int-accumulator-and-indexed-word-list.md). Same shape (a y position,
two zero-terminated lists of text ids, the second may be NULL, y advanced by an `s16` callee's result), plus a tail that
draws one more pair from a third pointer parameter at `y + 0xF`, with a byte flag choosing the mode
(`(-(flag != 0) & 0x13) | 1`). The autopilot's m2c draft had y, its copy and the tail's `y + 0xF` typed `s16`, both
loops as m2c pointer walks, and saved best 700.

The source change, and the measured result before and after (scores, the judge used):

App judge through `fast_judge.py`, the final source confirmed with `compile_and_diff` (matched, 0). From the saved best:
1. y's whole copy web declared `s32` (the parameter, m2c's copy `var_s1 = arg0`, and `temp_s1 = var_s1 + 0xF`), with
   `(s16)` at each use as a call argument: 700 -> 100. The target sign-extends the callee's result before `addu` and
   truncates y only at the calls, as in the sibling; the tail's `addiu $s1, $s1, 0xF` followed later by
   `sll $s1, $s1, 16; sra $s1, $s1, 16` is the same rule (the sum kept wide, narrowed once where it is first passed).
2. The second list's walk as an index loop, `i = 0; do { .. arg2[i] ..; i++; y += h(); } while (arg2[i] != 0);`: 100 -> 30.
3. The parameter itself as the accumulator, m2c's copy dropped (library `parameter_copy_drop`): 30 -> 0.

Each alone: 100, 675 and 715. Pairs: 1+2 30, 1+3 70. Only all three give 0.

Failed experiments that would otherwise be repeated:

- Declaring the callee's prototype `s32` and casting its result, `y += (s16) h();`: no change (700 from the best),
  since the extension already comes from the wide accumulator.
- Keeping the second loop a pointer walk with a pointer of its own (`q = arg2`): 70, the hoisted width shift in the wrong
  register, as in the sibling.

What is controlled evidence and what is one function:

Two functions now, from the same game and file: the sibling and this one need the same three edits, in the same
order of effect. The library (0.6.1131 slot build, every module and all 483 rules) has no child below 700 from the
saved best; after edit 1 only `parameter_copy_drop` improves. Edits 1 and 2 are repair requests 1797912568-fb39 and
1797912568-2e76 (filed from the sibling), which this function also witnesses.
