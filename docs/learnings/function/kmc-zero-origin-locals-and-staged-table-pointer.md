---
title: A distance from a zero origin kept in three float locals, and a halfword table read through a table pointer, column pointer and scaled row (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 100-instruction path search of an N64 racing game (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`): from a racer's
path slot it picks a path list (`{u16 count; s16 pad; Point *points;}`, 8-byte points of three `s16`), reads a start and
an end index from a halfword table indexed `[racer field][path]` (rows of 0x50 bytes), and keeps the index of the point
nearest the origin (`d = dx*dx + dy*dy + dz*dz; if (d < best) ...`), then stores the path, the index and calls a setter.
Two things the saved best (2570, an m2c draft) could not give:

- the target subtracts three different float registers in the loop, one zeroed with `mtc1 $zero` before the branch and
  copied twice with `mov.s` (`$f12`, `$f8`, `$f10`); m2c wrote `(float) p->x - 0.0f` three times, which uses one register;
- each table read keeps the table's address whole (`lui $a0, %hi(T); addiu $a0, $a0, %lo(T)`), adds the scaled column to
  it, then the row offset (`sll v1, col, 1; addu v1, v1, a0; addu v1, v1, row80; lh a3, 0(v1)`), with the row's
  multiply first; every array spelling folds `%lo(T)` into the load.

The source change, and the measured result before and after (scores, the judge used):

The app's judge worker (`fast_judge.py`), the final source confirmed with `compile_and_diff` (recorded 0):

- the three zeros as float locals, `x = 0.0f; y = 0.0f; z = 0.0f;` (or `z = x = y = 0.0f;`) after the setup statements,
  just before the first `if`: 2570 -> 1860. Set at the top of the body (before `best = 1e20f`) or as initialisers: 740
  where the late placement is 0, since the first scheduler then emits the `mtc1` first.
- each read staged: `row = R * 0x50; tbl = T; col = tbl + path; v = *(s16 *) ((u8 *) col + row);` (block-scoped locals
  work as well): 2570 -> 1545 alone (the rule's block form, the column local at both reads: 1765), 630 with the zeros. The
  table must be a pointer local set before the column's sum, and the row's offset computed first and already scaled.
- the second read's column re-read from the record after the `if`/`else` join (not the local loaded before it): 300 -> 0
  with the others. The target reloads it (`lh $v0, 0x2A8($t1)`): cse forgets memory at the join's label.
- the loop's cursor (`v1 = points + i * 8; ...; v1 += 8;`) written as `points[i].x`: m2c's cursor leaves a second
  induction pointer (`addiu $a0, $v1, 4; lh -2($a0)`); 630 -> 0 with the rest.

Why (gcc-2.7.2 source, `sched.c` `rank_for_schedule`): every insn in these blocks sets a pseudo once, so they all get
the same boosted priority and ties go by insn order (the higher LUID is placed later, scheduling backwards). The target's
order (row multiply, `la`, column shift, sums) is the RTL order of a row offset computed first, then a pointer local set
to the table, then `table + col`. Written as an array, fold puts the constant address last, the column's shift is emitted
before the `la`, and combine folds the symbol into the load's `%lo`. `T[row][col]` gave `(row*80 + T) + col*2`.

Failed experiments that would otherwise be repeated:

- `D[row][col]` (2-D extern), `D[col + row * 40]` (flat), `(&D[0][col])[row * 40]`, `*(s16 *)((u8 *)&D[col] + row * 0x50)`,
  `*(s16 *)((s32)D + col * 2 + row * 0x50)`: all fold `%lo(T)` into the load (2020 with the typed rewrite).
- `col = &D[0][col]; v = col[row * 40]` (no table pointer): no fold, but the column's shift comes before the `la` (705);
  operand orders `col[row]`, `row[col]`, `*(row + col)` compile identically.
- one shared table pointer for both reads: 1135 where one per read is 0.

What is controlled evidence and what is one function:

One function. Each edit's score above is measured from the saved best and from the exact source. Both missing steps are
now decomp-repair rules (#4347): `float_zero_origin_locals` (the three zeros) and `halfword_table_row_column_stage` (the
staged read). From the saved best: 2570 -> 1860 -> 830 with the two rules, then `prove_chain.py --families all
--max-judged 0` reaches 0 with `goto_loop_weight_fence`, `product_inline` (the column re-read after the join) and
`binary_add_operands_stage_swap`. The matched source has the clean index loop instead of that chain's goto fence.
