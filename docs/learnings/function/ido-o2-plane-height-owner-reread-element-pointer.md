---
title: IDO -O2, a record pointer in $v1 where the target has $t0 and every temporary one too low: the last read goes through its owner, `cell->mesh->vtx`
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-23
families: [ido_record_first_read_through_owner, ido_element_address_into_base_local, ido_float_divisor_member_read_in_place, ido_float_divisor_member_products_exchanged]
---

What the function (or case) looked like and the exact compiler and flags:

A 164-instruction N64 lookup of a surface's height at a point (project default `ido-7.1`, same flags): a packed id picks
a cell, a row and a triangle, a call gives the point's local coordinates, another the plane's normal, then
`h = (n.x * (v.x - x) + n.y * (v.y - y)) / n.z + v.z`. The saved best had only register rows: the target keeps the cell
pointer in `$t0` and the row pointer in `$v1` (`addu $v1, $t5, $t8; lw $t9, 0x10($v1)`), ours had `$v1` and `$v0`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge`, `ido-5.3`; the exact source was then accepted by the app. From the near-match:

| step | score |
| --- | --- |
| near-match (240 under `ido-7.1` too) | 240 |
| `vtx = mesh->vtx` read through the owner, `vtx = cell->mesh->vtx` | 115 |
| the row's local holds the element's address, not the table's base | 5 |
| the divisor `n.z` read in place, not through a local, and the sum's products turned back round | 0 |

- The common load is found by uopt, so the longer spelling adds no instruction; it gives the owner one more use, which
  changes the registers. `mesh->rows` read through the owner instead is worse than `vtx` (90 against 10, `ido-7.1`).
- The last step is two edits that are each worse alone (5 -> 32, 5 -> 37). The sum's products had been swapped earlier
  (297 -> 265) only to make up for the local: a gain from an unnatural operand order may be hiding another edit.
- The compiler: with the C right, `ido-7.1` still differs in two rows (10). It narrows an `s16` argument in place
  (`sll $a0, $a0, 16; sra $a0, $a0, 16`); the target and `ido-5.3` go through a temporary (`sll $t8, $a0, 16; sra $a0, $t8, 16`).
  See finding/ido53-narrows-into-temporary-and-file-profile.md. At 240 the two compilers scored alike, so an early trial
  of `ido-5.3` said nothing.

From a draft in m2c's spelling, with the call's `(s16, f32 *, f32 *)` prototype, two `s16` out slots and the third
coordinate converted before the test written by hand (1836 -> 492): the first three rules give 382, 272 and 235, then
`self_assign_compound` 20 and `base_offset_record_address` 0.

Failed experiments that would otherwise be repeated:

- 24 declaration orders, split locals and empty `if`s on the pointers (`if (row) {}` adds a branch, 3303).
- Ten spellings of the negated `s16` argument under `ido-7.1`: identical code or worse.
- `&vtx[i]` kept in a pointer local (20): the subscript at each read, `vtx[tri->v0].ob[0]`, is exact.

What is controlled evidence and what is one function:

One function. Each step was measured by itself; why one more use moves the owner past `$v1` was not traced in uopt.
