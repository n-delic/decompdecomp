---
title: KMC GCC 2.7.2 a [row][col] table inside a record: the table pointer as its own statement, the row in bytes added last
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 27-instruction N64 track helper under the
project's KMC GCC 2.7.2 profile, `-G0 -mips3 -mgp32 -mfp32 -O2`, returning the next segment index or, at the last
segment, an entry of a table of `s16 [][40]` that sits 0x2E bytes into a global record whose first member is the row
(`rec->cur`). The target loads the record's address once, reads the row through it, then adds the table offset as its
own instruction and adds the column before the row:

```
lui $a0, %hi(rec); addiu $a0, $a0, %lo(rec); lh $v0, 0($a0); addiu $a0, $a0, 0x2E
sll $v1, $v0, 2; addu $v1, $v1, $v0; sll $v1, $v1, 4      ; row * 80
sll $v0, $a1, 1; addu $v0, $v0, $a0; addu $v0, $v0, $v1; lh $v0, 0($v0)
```

The saved best (125) indexed the table as `(s8 *)` bytes by the column, a wrong address (the target scales it by 2);
the faithful `s16` index of the same expression scored 255.

The source change, and the measured result before and after (scores with `fast_judge`, the app's judge; the last one
confirmed by `compile_and_diff`):
1. A record view (`s16 cur; u8 pad[0x2C]; s16 start[1][40];`) read as `(p->start[0] + col)[p->cur * 40]`: 280. The order
   is right, but fold reassociates the table's +46 out of the index sum and it lands in the load (`lh $v0, 0x2e($v0)`).
   `p->start[p->cur][col]` is 335: the row is added first.
2. The table pointer as its own statement, `q = p->start[0]; return (q + col)[p->cur * 40];`: 30. Fold no longer sees the
   constant inside the sum, so the `addiu base, 46` stays its own insn. Only `$v0`/`$v1` swapped.
3. `row = p->cur * 40;` set before `q`, `(q + col)[row]`: 10. Only the last `addu` differs: the RTL is
   `(plus (row*2) col)` (`-dr`); the scaled index of the pointer sum is expanded first and local-alloc ties the sum to
   that first, dying operand, so the sum takes the row's register.
4. The row in bytes, added through a byte cast: `row = p->cur * 80; q = p->start[0]; return *(s16 *) ((u8 *) (q + col) +
   row);`: 0. With no MULT in the outer plus it stays `(plus col row)` and the sum ties to the column's register.
   `(s32)` for the cast, `40 * sizeof(s16)` for 80 and `&q[col]` for `q + col` are all 0 as well.

Failed experiments that would otherwise be repeated: 24 spellings of the final index after step 2 (`(arg1 + q)[...]`,
`40 * p->cur`, `*((q + arg1) + p->cur * 40)`, `(s16)` on the return, ...) compile to identical instructions (grid.py's
hint); so do 24 after step 3 (`row[q + col]`, `q[col + row]`, `*(q + row + col)`, row as `s16`/`u32`/`int`). `q += col`
or `q = &q[col]` as statements before the read: 310. One combined index `q[col + p->cur * 40]`: 625. prove_chain
`--families all` (decomp-repair v0.6.716): nothing from the saved best; `product_split_sum` 280 -> 255 from step 1;
`run_weight_scope` (a scaffolding scope) 30 -> 10 from step 2; nothing from step 3. Repair list request 1797901830-2c72.

What is controlled evidence and what is one function: one function, no scaffolding in the match. The two compiler facts
(tree fold moves a constant offset out of an index sum into the load unless the base is a separate statement; a pointer
sum puts the scaled index first, so a byte-offset row added through a cast keeps the column first) are read from the
`-dr` dump of this function, not from a controlled program.
