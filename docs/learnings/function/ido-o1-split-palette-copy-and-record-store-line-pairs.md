---
title: an IDO -O1 room-set loader, a block copy split at a neighbour's symbol, and a record's stores two to a line
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 573-instruction N64 loader that copies three 32-byte palette rows of the chosen room set into
the current ones, loads the set's objects in a `switch`, and does a shorter version for more players. The search's best held 1689:
nearly every row a register row, the frame 0x38 for the target's 0x28.

**By hand (1689 -> 62 -> 40 -> 0).** The palettes typed as arrays of a 32-byte record (`typedef struct { s32 w[8]; } Pal;`) and
subscripted, `Cur[1] = Sets[arg0 * 3 + 1]; load(&Cur[1], &Sets[arg0 * 3 + 1]);`, with the five stack scalars as one record,
gave 62, only stack rows. An unused `s32` declared after the record: 40. The record's stores two to a line: 0.

**The same as small edits on the saved best**, each a decomp-repair rule's child, scored by the exact judge:

| edit (rule) | alone | in this order |
|---|---|---|
| the copy whose first word m2c stored through the next symbol (`G = t[0]`, then seven words) as one eight-word assignment, address temporaries written into the copies (`split_block_copy_rejoin`) | 1515 | 1515 |
| `arg0 * 0x60` as `(arg0 * 3) << 5` (`stride_product_two_shifts`) | 1672 | 73 |
| `s16 sp26; s16 sp22; s8 sp21; s8 sp20;` as one record, its stores in line pairs (`frame_bytes_halfwords_record_pairs`) | 1703 | 28 |
| the `register` local nothing reads any more, dropped (`unread_register_local_drop`) | no site | 26 |
| `s32 pad;` after the record (`frame_record_pad_below`) | no site | 0 |

What each shows at -O1:

- `sll $t8, $t6, 2; subu $t8, $t8, $t6; sll $t9, $t8, 5` (the last shift into another register) is an index times the element
  size, `(x * 3) << 5` or a subscript `[x * 3 + k]`. One product, `x * 0x60`, shifts in place and moves every later temporary.
- An unread `register` local still costs a saved register's home: `$ra` at 0x1C instead of 0x14.
- as1 orders stores by source line. Five constant stores to one record in the target's order (`sb 0x21; sb 0x20; sh 0x24;
  sh 0x22; sh 0x26`) need two, two and one to a line. All 32 layouts of the five statements and the call after them were scored:
  one statement to a line is 40, all on one line 210, and only two-two-one is exact. Two swapped neighbours in a run of constant
  stores mean those two share a line (`record_member_store_line_pairs`, 40 -> 0 on the source that already has the record).

Failed: rejoining the split copy but keeping its address temporary is worse (1876), and inlining the temporary without rejoining
the copy does not compile (the split copy reads it twice). None of the library's 248 other children of the saved best improved it.

The scores are controlled edits on one function; the reasons given for IDO's choices are hypotheses (no compiler source).
