---
title: an IDO -O1 square registration on a 10-column board, exact from typed records and register locals that fill the frame's holes
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 231-instruction N64 routine that finds a free slot in a record table, copies a
three-word vector per kind, marks a 4x4 square of cells and removes the pieces they belonged to. The saved best held
3236 after a dozen sessions that each edited it a little. Three of its reads and writes were wrong (a byte read one
below the record, an inner counter never stored back, a `void **` stepped by a byte count).

Written once from the target's assembly with typed records, the first compile judged 39 (`-mips2`: 2279). Then:

| edit | score |
|---|---|
| first typed rewrite | 39 |
| the scan's steps both in the `for` header, pointer first: `p++, i++` | 19 |
| + the x and y halfword stores on one source line, and the frame's two holes filled (below) | 0 |

From the saved best, each step as a decomp-repair rule (PR #4268), in this order:

| rule | alone | together |
|---|---|---|
| `guarded_sentinel_scan_for` | 2966 | 2966 |
| `frame_words_struct_copy` | 1892 | 1622 |
| `frame_halfword_triple_record` | 3236 | 1612 |
| `halfword_pair_by_value_argument` | 3092 | 975 |
| `nested_countdown_goto_for` | 2955 | 665 |
| `signed_byte_pair_argument_locals` | 3393 | 555 |
| `word_pointer_byte_step_cast` | 3086 | 405 |
| `headed_table_record_element` | 3320 | 263 |
| `element_read_through_new_pointer` | no child | 70 |
| the declaration block (repair list, 1797928285-9983) | | 0 |

What each decides at -O1:

- A `register` local has a frame home too. The holes above and below a 12-byte record at 0x78 were the homes of the
  first two register locals: `register p; Vec sp78; register i; Pair sp70; Triple sp68; register ...`. Pads of the same
  size give the same homes but leave the frame too large. Registers `$s0..$s7` follow the declaration order as well,
  so the target's register numbers and its holes together fix where each one is declared.
- `lwl/lwr` from the frame, then `swl/swr 0x4($sp)` and `lw $a1, 0x4($sp)`: a record of halfwords passed by value.
- `lw $at, 0(r); addiu d, $sp, N; sw $at, 0(d)`: a struct assignment, never word stores.
- A table behind a one-word header, `G->e[c + r * 10]`, loads the base between the index's `sll` and `addu` and adds it
  first; the byte sum `(G + (c + r * 10) * 4) + 4` adds it last and rotates every later temporary. All sites must
  change at once (215 -> 95 or 140 with one, 0 with both).
- `p++` in the loop's body, or `i++, p++` in the header, puts the counter's step before the pointer's.

Not needed for the match: the `switch` for m2c's `if (k != 1) { if (k == 2) .. } else ..`, and `for` loops in place of the
guarded `do` over the square (both judge the same).

Failed: the third halfword local as a scalar of its own (4), a narrow local declared between the two frame records (its
register moves to `$s1`, 90).

Controlled evidence: the leave-one-out scores above were each measured on the finished source. The rules are proven on
this one function; they were judged with the app's isolated judge and the match recorded by the app.
