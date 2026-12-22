---
title: KMC per-wheel callback, row tables declared by their shape and a scale test in each arm
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
families: flag_test_body_into_arms, flat_table_row_subscript, comma_reassigned_value_else_if, masked_local_signed_narrow, callee_arity_trim, narrow_widening, branch_orientation, ido_sp_frame_gaps
---

What the function (or case) looked like and the exact compiler and flags:

A 303-instruction per-wheel effect callback in an N64 racing game (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It reads
a racer's record and state rows (strides 0x2C8 and 0x8B4), clamps an offset, builds a position and a 3x3 matrix on the
stack, and scales the matrix by one of two table values and by one of two globals' table entries. The saved best was
m2c's draft at 5120 after 59 attempts.

The source change, and the measured result before and after (scores, the judge used):

From the draft, each edit judged with the app's judge (`fast_judge.py`; the app recorded 0):
- The 3x3 matrix frame array sized for nine floats (m2c had `f32 sp20[4]`; the frame is 0x88). `[10]`, the gap to the
  next home, is exact too.
- The stray third argument of a two-parameter callee dropped (`callee_arity_trim`).
- The `& 0xF` index as `s16` (or `s8`, `masked_local_signed_narrow`): the target copies it (`move $s3, $a1`, later
  `move $v1, $s3`) the way a narrow local's conversions do. Kept `s32`: 465.
- `s8` fields read into `s32` locals (`lb` straight into the argument register, no `sll; sra` at the use): 200, 860, 100
  each when left narrow (`narrow_widening`).
- A 21-byte row table picked by a state byte as `extern s8 T[][21]; T[row][b]`: the target loads the table address
  before the row product. m2c's `*(s8 *)((row * 0x15) + T + b)` on `extern char T[]` is 720.
- A halfword table as an extern of one-member records, `extern struct { u16 a[0x8B4 / 2]; } T[]; T[racer].a[idx]`: the
  target adds the symbol to the row before the index. m2c's byte sum is 455, `u16 T[][0x45A]` 610, the record cast at the
  use 600.
- The `if (s != 1.0f) scale(m, m, s);` after the two-table pick written in both arms: the target loads `1.0f` in each arm
  before the table load (merged: 1115).
- m2c's `v = A * 4; if ((A != 0) & c || (v = B * 4, (B != 0) & !c)) { scale(m, m, *(f32 *)(T + v)); }` as `if (..) { ..(A * 4) } else if
  (..) { ..(B * 4) }` (m2c's form: 745); its comma clamp `v = 0.0f; if (x < 0 || .. || (v = 0.4f, x > 0.4f)) x = v;` as an
  `if`/`else if` (35, the library already undoes it).
- The arms of the `> 64.0f` sound pick in the order that gives `bc1fl` (400 the other way, `branch_orientation`).

Failed experiments that would otherwise be repeated:

- `char *` bases with inline `M2C_FIELD(rec + idx * 0xC, f32 *, 0xC0)` reads: 10 (the sum's operands come out index first).
  m2c's own element pointer temps (`temp_a0 = rec + (idx * 0xC); M2C_FIELD(temp_a0, f32 *, 0xC0)`) or typed records
  (`((Rec *) rec)->pts[idx].x`) are exact.
- A `u8` or `u16` index: 2250. `m2c_field_byte_sum_member_rows` on an integer base: 10.

What is controlled evidence and what is one function:

Each score above is a single edit reverted from the exact source and judged, on this one function. The rules
`flag_test_body_into_arms` (a literal test), `flat_table_row_subscript` (a narrow field column) and the new
`comma_reassigned_value_else_if` (decomp-repair #4587) each turn their reverted source back into the exact one. Two steps
need the rule engine and are on the repair list: `row_table` accepting the app's `extern char T[]`, and retyping an extern
as an array of record rows.
