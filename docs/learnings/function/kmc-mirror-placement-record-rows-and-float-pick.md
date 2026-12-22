---
title: A point placer's flat float tables are record rows, its matrix rows are read by the outer counter, and a `?:` operand is picked first (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 158-instruction N64 function, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. For each animation group it allocates a
slot object (four entries of 0x14 bytes after an 8-byte header), stores it in a pointer table, and places each entry: a
point read from a table of 12-byte rows (picked by a byte table), its x and y negated when a mirror flag is set, y offset
by one of two float globals depending on the group count, passed through the group's 0x30-byte matrix, plus the
matrix's third row times 3200.0f. The saved best (8257, 21 attempts by other agents) had m2c's shape: three `extern f32`
tables read `T[kk * 3]`, an `s8` index, a byte offset `s6 += 0x30` for the matrix, a cursor stepped 0x14, and two
separate `if (gMirrorMode == 0)` tests with the y offset chosen between them.

Target idioms that gave the source away:
- `lui $at, %hi(T); addu $at, $at, $v0; lwc1 $f, %lo(T)($at)` for every table read, where the flat `f32 T[]` hoists each
  table's address into a saved register (`$s7`, `$fp`, an extra frame row each).
- `addu $s2, $s6, $zero` in the inner loop's preheader: loop.c hoists the inner loop's invariant `i * 0x30` and then
  strength-reduces the outer giv into `$s6`, leaving the copy. The source read `G[i]` by the outer counter.
- One `bnez` on the mirror flag with two whole arms, each with its own group-count test and both constants' loads,
  meeting at a cross-jumped tail that reuses the arm's `$v0` (the row offset) for the z read.

The source change, and the measured result before and after (scores, the judge used):

The app's judge-worker (`fast_judge.py`), confirmed by `compile_and_diff` (0, byte-identical):
1. A typed rewrite: `typedef struct { f32 x, y, z; } Vec3f; extern Vec3f T[];` read `T[kk].x`, an `s32 kk`, matrix rows
   `extern Mtx43 G[];` (`f32 m[4][3]`) read `&G[i]` and `G[i].m[2][0]`, entries `p->e[j].x`, both mirror tests one
   `if`/`else`, the y offset as `a[1] = T[kk].y + (n >= 2 ? A : B);`: 8257 -> 3045.
2. The offset picked first, `if (n >= 2) { base = A; } else { base = B; } a[1] = T[kk].y + base;` in each arm: 695.
   GCC 2.7.2 loads the sum's left operand before the `?:` branches; the target loads the chosen global first.
3. The entry record 0x14 bytes (a `s32` after the two `s16`; I had left it out): 545.
4. `a[2] = T[kk].z;` in both arms (the target's tail is cross-jumped from both): 5.
5. `p = D[i] = allocSlotObj(..);` (the store takes the call's `$v0`; `p = alloc(); D[i] = p;` stores `$s3`): 0.
   `D[i] = alloc(); p = D[i];` is exact too; `D[i] = p = alloc();` is 5.

The library: from step 3 `join_store_into_leaves` and `outer_cursor_entry_copy` give 545 -> 5 -> 0; step 2 is the new
rule `ternary_sum_operand_float_pick` (decomp-repair #4719, the same 545 from 2895 with a block-local `f32 picked`).

Failed experiments that would otherwise be repeated:

- Measured on the matched source, each m2c spelling put back alone: the two mirror tests split with the offset chosen
  between them 4031 (merged, with `a[2]` after the join, 1726); the matrix as a byte offset `(char *) G + s6 + 0x18`,
  `s6 += 0x30`, 581 (prove_chain stops at 275).
- From the saved best: `s8 kk` -> `s32` 7352 (the library's `narrow_widening` finds it); the tables as one `Vec3f`
  record 5567, the same as each table `extern f32 T[][3]` read `T[kk][0]` (the library's `flat_table_row_subscript`
  would give that, but its `row_table` takes integer element types only: on the repair list).
- The brief's "closer attempt" under `-O1` (6752) was not needed: the typed source matched under the function's own
  `-O2` profile, with no profile change.

What is controlled evidence and what is one function:

One function. The `?:`-operand order (step 2) is a general GCC 2.7.2 evaluation order, controlled by the rule's two-arm
child against the same source; the rest are this function's source shapes, each measured against the matched source.
