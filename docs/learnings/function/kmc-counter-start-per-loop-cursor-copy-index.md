---
title: a copy loop's counter set before each loop and its cursors as the counter's index (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 55-instruction N64 per-racer callback (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2, the function's own profile): it
reads a racer index from its argument record, and when a global byte is clear tests a flag word in the racer's 0x2C8-byte
record and its `s16` argument, then copies 16 halfwords from a table into entries 0x80..0x8F of a palette the racer's
0x18-byte entry points at, plain or plus 0x3001 by the test. The agent best (560) had m2c's form: the record base in a
local and the row sum `base + k * 0x2C8 + 0xFC` inside the `if`, and `i = 0x80;` once above the test with two cursor
loops (`dst = (u16 *)((u8 *)p + 0x100); src = T; do { *dst = *src; src++; dst++; i++; } while (i < 0x90);`).

The source change, and the measured result before and after (scores, the judge used):

1. The row's address computed into the base local before the `if` (`k = ...; rec = (u8 *)G + k * 0x2C8; if (...) {
   f = *(s32 *)(rec + 0xFC) ...`): 560 -> 140. The target does the `k * 0x2C8` shifts and the base's `addu` (in the
   `bnez`'s delay slot) before the branch. Only register rows were left: the counter in `$a2` where the target has `$v1`,
   the cursors in `$a0`/`$v1` where it has `$a1`/`$a0`.
2. The counter set right before each loop and the cursors written as its index, `i = 0x80; do { ((u16 *)((u8 *)p +
   0x100))[i - 0x80] = T[i - 0x80]; i++; } while (i < 0x90);` (or `for (i = 0x80; i < 0x90; i++) p[i] = T[i - 0x80];`
   with `u16 *p`): 140 -> 0. loop.c makes both cursors itself from the index form, and one `i = 0x80;` above the branch
   is a single pseudo across both arms.

Judged with `fast_judge.py`, then the app's `compile_and_diff`: byte-identical. decomp-repair rules
`base_local_row_sum_before_branch` and `counter_start_cursor_copy_index` (decomp-repair #4193) make the two children
from the 560 source in that order.

Failed experiments that would otherwise be repeated:

- The index form with the counter still set once above the `if`: 140 (no change), in three spellings (`for (; i < N;
  i++)`, `do`/`while`, the cursor's own base or `(u16 *)p`).
- The counter set before each loop with the cursors kept: 465.
- Step 2 without step 1: 450.
- The app's pinned library from the 560 source: 510 after 800 judged children (`consumed_value_reuse`, reusing the
  index local for the palette pointer, gives 140 -> 100 and is not the source).

What is controlled evidence and what is one function:

One function. Each half of step 2 alone was measured (140 and 465), so the combination, not either half, is the fix;
that the shared start is one pseudo across both arms is a hypothesis from the register rows, not read from the dumps.
