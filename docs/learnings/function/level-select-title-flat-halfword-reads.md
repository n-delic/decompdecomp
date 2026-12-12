---
title: Level-select title reads as one flat halfword table (222 -> 22 -> 0)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags: a 1016-instruction N64 level-select menu
loop (SN GCC 2.7.2, `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`). It draws a three-part title for the
selected level from a table of `{ s16 x, id; }` pairs, three per level (`D_8008B344`, 12 bytes a row), the row taken
from a byte table each time (`rows[shown]`, reread after every call). The target keeps `&table + 2` (the first `id`)
in `$s0`, set in the first title's block (`lui/addiu $s0, %hi/%lo(table+2)`); the first `id` read is absolute
(`lh %lo(table+2)($at)` off `row * 12`); every later read computes its own sum with the base first
(`addu $v0, $s0, $v1; lh 4($v0)`, then again `addu $v0, $s0, $v1; lh 2($v0)` for the `x`); and the frame is 0xD8.
The saved best (222 after eleven agents) had the reads as `table[row][0].id` plus a fenced byte pointer
`do { tbl = (u8 *)&table + 2; } while (0);` read as `*(s16 *)(tbl + (row * 6 - 1) * 2)`: every sum came out
offset first (`addu $v0, $v1, $s0`), the third title shared one sum (a missing `addu`), and the frame was 0xB8.

The source change, and the measured result before and after (scores, the judge used):
- Every title read written as a flat halfword subscript of the table, the byte pointer and its fence gone:
  `y = ((s16 *) table)[rows[shown] * 6 + 1]; if (y != 0) f(x + ((s16 *) table)[rows[shown] * 6], 0x14, y, ...);`
  and `+ 3`/`+ 2`, `+ 5`/`+ 4` for the other two parts (`extern s16 table[];` with `table[...]` is the same code).
  222 -> 22 (fast_judge, the app's judge-worker): every body row matched, only the frame left (0xC0 against 0xD8).
- The last 22: the app's own repair pass on that submission wrapped `sel & 1` (twice) and `frame & 1` in the
  `spill_normalize` inline helper (`(short)` through shifts); each inlined parameter is one more unused 8-byte spill
  home, three of them closed the 0x18. Recorded 0 in the app (`compile_and_diff`). The match relies on that helper:
  value-preserving scaffolding, not source the game had.

Why (read in the compiler, `-da` dumps and the 2.7.2 sources): `table[row][col].member` is expanded through
`get_inner_reference`, and every read folds into one absolute `(plus (reg row*12) (const table+k))` address: no base
register at all. A flat subscript `t[row * 6 + k]` goes through `pointer_int_sum`, which moves the constant onto the
pointer, and cse keeps `table + 2` (the first one it needs in a register) in a pseudo; the later reads are
`(plus base (reg row*12))` with the base first, and because combine only splits each read's `(plus (plus base off) k)`
after cse has run, nothing shares a sum. In the base's own block combine folds the first read back into the absolute
load and, the base still being live, re-emits its set as the new i2; the read's dead address register keeps a
`(use (reg))` (combine.c `distribute_notes`), and reload gives that pseudo a stack home nobody touches: one 8-byte
frame slot (0xB8 -> 0xC0). A user pointer set to `table + 2` (in a fence or not) does give the base register, but cse
knows its constant and swaps it to the second operand (cse.c `fold_rtx`: a commutative operand with a known constant
goes last), so the order stays offset first. Hypothesis, not checked in the source: the target's other unused slots are
the same kind of combine `USE` or inlined-parameter homes; the four event-sequence ones are combine `USE`s, checked.

Failed experiments that would otherwise be repeated: `table[R][j].id` everywhere (2612: everything absolute, the base
register gone); a user `s16 *p = &table[0][0].id;` placed at the function top, the loop top, before the `if`, in a
fence or after `x` (1702-2167: offset first, sums shared); a row pointer `Txt *t = table[R]` or an element pointer
`t = &table[R][j]` per title (1707, 2277: base `table`, not `table + 2`, sums shared through `t`); `(s16)`/`(u16)`/`(u32)`
casts on the index (the base comes, the order does not); `table[R * 3 + j].id` on a one-dimensional record table, or
`table[R][k]` on `s16 table[][6]` (absolute, like the record form). Only the flat subscript `[R * 6 + k]` of a halfword
pointer gave the target's shape.

What is controlled evidence and what is one function: the three title spellings were compared in a 15-line snippet
compiled with the same cc1n64 and flags (same instructions as the whole function for each spelling); the 222 -> 22 is
one function; the `spill_normalize` frame step is the app's existing repair. decomp-repair `record_grid_flat_index`
writes the flat subscript for a two-dimensional record table and for byte pointers to it (both one child).
