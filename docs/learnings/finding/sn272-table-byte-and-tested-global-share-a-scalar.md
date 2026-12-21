---
title: a table byte and the next tested global kept in one scalar give the row `$v0` and the column `$v1`
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2
evidence: verified
date: 2026-12-21
---

A 58-instruction N64 phase-change function (a counted loop of calls, then a byte read from a two-level table and
stored to a global, then an `if` on another global). It was saved under another profile; the profile that matches is
`sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The target computes the row in `$v0`, and the column, the
sum and the byte in `$v1`: `lh $v1; sll $v1,$v1,1; addu $v1,$v1,$v0; lbu $v1,1($v1)`, then `lh $v1` of the tested global.

The source change, and the measured result (`fast_judge.py`; the 0 was confirmed by the app's own trial and saved):

| source | score |
|---|---|
| `T[a][c].b` in one expression, whatever the record types | 685 |
| `row = T[a].e;` then `row[c].b` | 50, row and column have each other's registers |
| `row = &T[a];` then `row->e[c].b` | 10, registers right, the `addu` operands swapped |
| `row` as in the 50, then `t = c * 2 + (s32)row; t = ((u8 *)t)[1]; G = t; t = H; if (t == K)` | 0 |

- The row needs a statement of its own: the single expression adds the row and column indexes before the one shift.
- The one scalar holds the address, the byte and the tested value. Holding only the first two is 60; only the byte and
  the tested value is 50; an `s16`, `u16` or `u8` scalar is 260 to 405. All three uses and `s32` are needed.
- Likely reason (GCC's published 2.7.2 allocator; this build has no public source): a sum with a pseudo of its own is
  tied to the column's quantity, whose priority then beats the row's, so it takes `$v0`. A pseudo with several deaths
  is left to global allocation, and the row is allocated first.
- In the loop, the word table must be declared as an array of 8-byte records (`T[I[i]].a`, not `T[I[i] * 2]` on
  `extern s32 T[]`): 55 -> 0, the two hoisted table addresses swap `$s1`/`$s2`. Casts at the use do not do it, only the
  declaration does.

Failed experiments that would otherwise be repeated: 5,352 combinations of four row types, locals for either index
(`s16`, `s32`, `u8`, `u16`), three statement orders, seven spellings of the sum and a `u8` or `s32` local for the byte never
went below 10.

Verified on one function; the same C is judged 50 without the shared scalar and 0 with it. decomp-repair rule
`table_entry_shared_scalar` (#3873) writes the scalar; the record declaration is on the repair list.
