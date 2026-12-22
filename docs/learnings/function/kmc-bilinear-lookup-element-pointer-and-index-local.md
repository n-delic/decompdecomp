---
title: A bilinear table lookup reads each row through one element pointer, and the next row's index is a local (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's speed lookup of 176 instructions (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own
profile). Early returns for low speeds read `table[0][0]` and `table[0][11]`; otherwise the speed gives a column and a
fraction (`/ 1150`, `% 1150`, clamped to 0..10), a second parameter gives a row and a fraction (`/ 14`, `% 14`, clamped to
8), and the result is `lerpS16(lerpS16(row's two elements), lerpS16(next row's two elements), rowfrac, 14) * 1.0f` over an
`s16 table[][12]`. The target keeps the table in `$s3`, the row in `$s0`, `col * 2` in `$s2`, the fraction in `$s1`, and
after the first call increments the row and scales it again (`addiu $s0, $s0, 0x1; sll $v1, $s0, 1; addu; sll 3; addu
$v1, $s3, $v1; addu $v1, $v1, $s2`).

The source change, and the measured result before and after (scores, the judge used):

The m2c draft (saved best 1098) was rewritten in the target's control flow with narrow parameters and direct returns; then
(app judge through `fast_judge.py`):
- `table[row][col], table[row][col + 1]` and `table[row + 1][...]` written out: 2064. `pointer_int_sum` (c-typeck.c, the
  distributive law for a subscript `i + k`) folds the next row into `+0x18` off the first row's address, kept in a saved
  register across the call.
- `row++;` between the lookups: 850 (the narrow row is re-truncated). An `s32 r = row + 1;` index local: 505.
- One element pointer assigned before each lookup, `el = &table[row][col]; f(el[0], el[1], ...); ... el = &table[r][col];`:
  0. Its address is the target's `(table + row * 24) + col * 2` (written out it is `col * 2 + (row * 24 + table)`), and the
  fraction then outranks the column in global allocation.
- With a `Row { s16 v[12]; } *` record type instead the written-out form was 105, and the element pointer gave 0 from there
  too (the recorded match).

decomp-repair rules `call_element_pair_pointer` and `subscript_sum_index_local` (RetroReversing/decomp-repair#4246) give
2064 -> 500 -> 0 from the written-out form.

Failed experiments that would otherwise be repeated:

- A separate block with its own pointer around each lookup: 15. The pointer must be one variable assigned twice.
- `table[(s32)(row + 1)]` and `(table + 1)[row]`: 2064 (still folded).
- A flat `s16 *` table indexed `row * 12 + col`: 890-900. A byte-offset sum `*(s16 *)((u8 *)table + row * 24 + col * 2)`: 505.
- `(table + row)->v[col]`, a `Row *p = table + row;` local, or `s16 *p = table[row].v; p[col]`: 100-105.
- Declaration order of the locals, or the quotient tested through its own temporary (m2c's `temp_v1`): no change (cse
  merges it). Computing the fraction before the column: 300.
- From the m2c draft, the current library chains 1098 -> 415 (`assignment_at_use`) -> 210 -> 195 and stalls on the
  goto-joined returns; rewriting that join as direct returns alone was worse (830-1863).

What is controlled evidence and what is one function:

One function. The `pointer_int_sum` folding is read from the compiler's source; why the element pointer gives the
target's operand order and allocation is measured, not traced to a pass (a hypothesis).
