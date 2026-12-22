---
title: A halfword cursor beside a counter is a table of one-element rows, T[a][i] (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: narrow_shift_table_index
---

What the function (or case) looked like and the exact compiler and flags:

An N64 name formatter of 46 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (its own profile, unchanged).
A `do`/`while` that runs once (`blez $s2` after `addiu $s2, 1`): `sprintf` into a 0x18-byte stack buffer from a word
table read at `(s16) arg1` and a word table read at the counter, a call on the buffer with `(s8) arg2` twice, and the
halfword result stored through `$s1 = gAnimFrameTable + (s16) arg0 * 2`, stepped by 2 in the `blez` slot. The prologue
computes the row address after the loop's hoisted invariants, interleaved as `sll $a0,16; lui; addiu; sra $a0,15; addu`,
the same order as the hoisted `&D[(s16) arg1]` (`sll; lui; addiu; sra; addu`).

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge (`fast_judge.py`, then `compile_and_diff`).
1. m2c's draft (510) reads the word table as `*(((s32) (arg1 << 0x10) >> 0xE) + &D)` with `extern M2C_UNK D;`: a byte
   offset added to a word pointer, scaled by four again (`sra 12` against the target's `sra 14`). Written
   `((s32 *) &D)[(s16) arg1]`: 360. decomp-repair rule `narrow_shift_table_index` (word sites, #4182).
2. Typed externs, `s16` parameters and a plain `do`/`while` (`i = 0; p = &T[arg0]; do { ...; i++; *p = f(..); p++; }
   while (i < 1);`): 410, every register right but `i` and the `(s8) arg2` copy swapped (priorities 0.52 against 0.59).
   A `do { } while (0)` around the body (`run_weight_scope`) fixes the registers (360), and then only the row address's
   place differs.
3. The cursor as its base indexed by the counter, the counter stepped after the store: `p[i] = f(..); i++;`: 60. Only the
   row address's `sra` sits before its `lui; addiu`.
4. The row base as a table of one-element rows, `extern s16 gAnimFrameTable[][1];` and `gAnimFrameTable[arg0][i] = f(..);`
   (the cursor dropped): 0. The ARRAY_REF expansion of the outer subscript extends the index, loads the base, then scales
   (the RTL dump of step 3 has `&T[arg0]` as extension, scale, base, sum); combine folds the extension and the scale into
   `sll 16; sra 15`, which keeps the scale's place after the base. The row stride equal to the element size (`sra 15` on
   halfwords) is what says the inner dimension is 1, which fits the loop's bound of 1 (one count for both).
From the draft after step 1, steps 3 and 4 alone give 360 -> 60 -> 0. Requested as one child on the repair list
(1797914094-3735): rules cannot rewrite the extern declaration and the body for the same symbol together.

Failed experiments that would otherwise be repeated:

- About 40 spellings of the row address are compiled to the same 60: `&T[a]`, `T + a`, `a + T`, `&a[T]`,
  `(s16 *)((u8 *) T + a * 2)`, `s32` parameters with `(s16)` casts at the use, a K&R definition, `p` set inside the loop,
  `for` against `do`/`while`, the order of `i = 0` and the `p` set.
- `p = T[a]` with the 2D declaration and `p[i]` at the store: 60 (the subscript must be at the store).
- A block-scope `extern s16 T[][1];` beside the file's `extern s16 T[];`: conflicting types, no verdict. Casts
  `((s16 (*)[1]) T)[a][i]` and `(*(s16 (*)[][1]) T)[a][i]`: 668.
- `T[a + i]`, `(&T[a])[i]`, `(T + a)[i]`: 668 to 1668 (loop.c keeps the base in a register of its own).
- The counter's step kept first with `p[i - 1]`: 480. A `for` loop: 700.

What is controlled evidence and what is one function:

One function. The expansion order of `&T[a]` against `T[a][i]` is read from this function's RTL dump, not from the
compiler's source; the reason combine leaves `sra 15` at the scale's place is a hypothesis.
