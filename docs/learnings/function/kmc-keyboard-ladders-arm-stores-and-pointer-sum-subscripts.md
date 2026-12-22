---
title: KMC -O2 name-entry keyboard, value ladders stored in every arm and base-first pointer-sum subscripts (3015 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 300-instruction N64 name-entry keyboard handler (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own
profile, unchanged). Four d-pad cases move a cursor global (`s16`) through a 9-column grid with three special keys
(-1, -2, -3): each is an `if (G == -1) .. else if (G == -2) ..` ladder ending in a range test or a `% 9` wrap. The
A/B case edits a name buffer through a global `u8 *` (`p[n + 2] = c`, a trailing-space trim loop, flags in `p[1]`).
The saved best was 3015: every ladder as m2c's join variable (`v = K;` per arm, nested `v = -3; if (G >= 3) { v = -2;
.. }` range tests, then `G = v;`), two flag updates at `p[0]` and a character-table read as `*(s32 *)(T + G)`.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge through `fast_judge.py`, confirmed by `compile_and_diff`.
- Two source errors from the diff's operand rows: the flag updates are `p[1] &= ..` (`lbu/sb 1($v1)`), 3015 -> 2415; the
  character table is a byte read, `*(u8 *)(T + G)` (target `lw %lo(T); addu; lbu 0x0`), 2415 -> 2215 (decomp-repair
  rule `big_endian_narrow_read_type`, its byte-table sites, #4376).
- The ladders as flat `else if` chains, still through `v`: 2205. Then every arm stores the global itself (`G = 0x22;`,
  .., `G = G - 9;`) and `v` is gone: 55. With the join variable the results are SImode constants equal to the next
  test's compare constant, so reorg drops the fallthrough's `li $v0, -2` as redundant with the `bne` slot's and turns
  the left-key ladder into a `beq` chain (6 rows missing); a store's operand is HImode and stays (hypothesis from the
  dbr dump: a `u16` result kept the `bne` shape but built the constants with `ori 0xfffe`). Writing the four ladders
  as `static inline` helpers that return the new value was 1405 (three of four right), and as helpers that store was
  55, the same as the plain arms: the helpers are not needed. Repair list 1797947796-3de5.
- The space key returns when the name is empty: the target's `blez` goes to the epilogue where ours went to the
  shared increment, so `if (n > 0) { p[n + 2] = ' '; }` is `if (n <= 0) { return; } p[n + 2] = ' ';`: 55 -> 45
  (reverted alone from the match: 10). Repair list 1797947796-e115.
- Nine register rows left, all the name buffer's `addu` with the index first: `p[n + 2]` written `*(p + n + 2)`: 45 -> 0.
  GCC 2.7.2's `pointer_int_sum` (c-typeck.c) moves a subscript's constant term onto the pointer, so `p[n + 2]` is
  `(p + 2) + n` and the index comes first; the pointer sum keeps the base first and folds the 2 into the access. Every
  site at once (one site alone 35-40): decomp-repair rule `subscript_constant_term_pointer_sum` (#4373).

Failed experiments that would otherwise be repeated:

A block-local copy of the cursor global in a ladder (an earlier agent): 3963, the copy takes `$s0`. The join variable
as `s32`: 2824. `(D + 2)[n]`, `*(D + (n + 2))` and `(&D[2])[n]` compile like `D[n + 2]` (45); only `*(D + n + 2)` is
exact. The dead volatile read written `D_80134840;` instead of `*(volatile u16 *)&D_80134840;` (the extern already
`volatile`): 250.

What is controlled evidence and what is one function:

One function. Each step was measured alone and in order; the reorg explanation for the join variable is a hypothesis
from the dumps and the `u16` control, not read in reorg.c. The `pointer_int_sum` behaviour is in the compiler source.
