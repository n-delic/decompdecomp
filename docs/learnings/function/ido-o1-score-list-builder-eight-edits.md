---
title: IDO -O1 score list builder: eight edits, most of them no better alone (660 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 365-instruction N64 function: it walks one row of a byte table (3-byte entries, rows 0x4B0 bytes apart), keeps the
entries inside a 4x4 window, scores them over a 4x4 byte grid on the stack and appends 8-byte records to a list of at
most 200. The saved best (660) had a frame of `-0x80` against `-0x70` and 114 register rows. Earlier sessions
looked for the extra 16 bytes in the stack buffer; they were in the `register` locals.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py`, confirmed by `compile_and_diff` (matched, linked bytes identical).

| edit | alone on the best | all edits up to here |
| --- | --- | --- |
| four `register s32` counters as `register u8`, `v++` for `v = (v + 1) & 0xFF` | 1224 | 1224 |
| an unread `register s32` local dropped | 1224 | 615 |
| the tail `if (v != 0) {...} f();` moved below the guard it was nested in (`v = 0;` just before the guard) | 650 | 605 |
| the limit guard's `*p = 0xC8;` as `*p = count = 0xC8;` (the target has `li $s0, 0xc8; sb $s0`) | 618 | 575 |
| `x >= p[0]` as `p[0] <= x` in an `&&` chain | 705 | 430 |
| the grid cell's index, column first and bytes read as record members (below) | 660 | 430 |
| integer-declared globals cast to `(u8 *)` where they are the base of a sum | 756 | 185 |
| the parameter's indexed address as the object's two arrays, `obj->pos[obj->sel[i]].b` | 715 | 0 |

The grid cell's index, `((row + p[1]) * 10) + (col + p[0])`, was the last row when the other edits were made first
(5 -> 0): `(col + pos->x) + ((row + pos->y) * 10)`, the column first and both bytes read as record members.

decomp-repair rules (pull request 4054): `limit_guard_store_chain`, `zeroed_result_tail_after_guard`,
`byte_pair_grid_cell_members`, `integer_base_indexed_record_pair`. Asked for on the repair list, because they extend
modules: `ido_register_byte_counter` (a counter read from a `u8`; the unread local dropped),
`conjunct_relational_mirror` (parenthesised chains), `ido_int_base_byte_pointer` (`extern s32` globals).

Failed experiments that would otherwise be repeated:

- The cell index: about 300 spellings gave the same one wrong `addu` (casts on either operand or the sum, `sizeof`,
  `* 1`, a comma, the operands exchanged, every grouping of the three terms, the base as a record, a 2D array or a byte
  pointer). Subscripts with the column first exchanged the row's `addu` instead (130), and members with the row
  first stayed at 5. A 2D array `[row][col]` scales the row by 30 and is another program (1280).
- The unread local kept as `register u8` (what matched another list builder,
  `ido-list-builder-byte-counters-record-index.md`): 33. Here it had to go.
- The globals declared `extern u8 *` with no cast at the uses: no change (430 -> 430).
- The parameter's address with only the base cast to `(u8 *)`: 185. One record without the `+ 7` inside it, or the outer
  record with the inner sum left as integers: 355 (from 430).
- Padding, a smaller or nested stack buffer, and other orders of the stack locals (earlier sessions): 660 to 1224.

What is controlled evidence and what is one function:

One function throughout. That a member read (`p->x`) and a subscript (`p[0]`) of the same byte can order an `addu`'s
operands differently in IDO -O1 is measured here (5 against 0, nothing else changed); why is not known, since IDO's
source is not public. The frame homes by declared width agree with `ido-flood-fill-byte-register-frame.md`, and the
base casts with the probe in `ido-list-builder-byte-counters-record-index.md`.
