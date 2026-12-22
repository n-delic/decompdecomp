---
title: IDO -O2 look-at style matrix builder: sixteen frame floats are one matrix copied out, and a slot stepped from itself
kind: function
compiler: IDO 5.3 -O2 -mips2 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 160-instruction N64 function that subtracts two points, normalises two vectors by the addresses of their components,
takes a cross product, scales an angle, and builds a 4x4 float matrix on its stack that it copies out in a loop of
three words a pass (`lw $at; sw $at`). The project's level is `-O1 -mips1`, where 126 attempts had stopped at 8451
(8131 under `-O1 -mips2`). The target has an `ldc1`, filled delay slots and floats kept in registers between
statements: IDO 5.3 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.

The source change, and the measured result before and after (scores, the judge used):

Written from the target with typed records it was exact on the second compile (`fast_judge.py`, then the app's own
profile change): three floats first, three vectors, the angle, the matrix, then the two results and the scaled angle,
and `*arg1 = mtx;`. The one correction to the first try (5989 -> 0) was to read the eye point into three locals
(`x = arg0->eye.x;`) and set the matrix's last row from them, not to step the vector from the matrix's elements.

From m2c's draft under the same flags, cumulative:

| edit | score |
|---|---|
| the draft | 11983 |
| the calls' arguments are the addresses only (m2c had `temp_fa0, NULL,` and a float's bits in front) | 9567 |
| `sp2C`..`sp68` are one record, stored by element and assigned whole; `sp88 = LOAD; .. sp88 = x - sp88;` | 3619 |
| the spill `sp18` dropped, the value two calls take kept in its slot `sp20` | 2195 |
| the third field read before the first subtraction; `-a.x` stored after `0.0f` | 62 |
| locals in the order of their homes, register-kept floats above the first `spXX` | 0 |

Leaving one out of the exact source: the record 9415, the slot stepped from itself 2921, the dropped spill 1635, the
field read 780, the negation's place 605, the declaration order 62.

decomp-repair #4410's rules `m2c_address_argument_float_guess`, `m2c_frame_slot_start_step`,
`m2c_frame_floats_copied_matrix` and `m2c_call_spill_slots` make the first three steps; `statement_slide` (twice) and
`ido_sp_declaration_order` of the library then reach 0.

Failed experiments that would otherwise be repeated:

- The saved best tuned under `-O1`, judged at `-O2`: 11931. Start from the draft, not from it.
- `prove_chain.py --families all` from the draft: 7281 at its cap; the record was not among the children
  (`addressed_frame_record` makes a record up to the next address taken, 0x50 bytes, and leaves the block copy).
- `write_only_local_drop` drops both spill slots at once. With `sp20` goes the only word that says where the variable
  belongs, and the chain stops at 2 (`0x98($sp)` for `0x20($sp)`).
- A record typedef inside the function: `ido_sp_declaration_order` makes no child. At file scope it does.
- The four 1.0f stores before or after the products, the matrix's last row before or after the subtractions, vectors as
  records or as plain floats: identical instructions.

What is controlled evidence and what is one function:

The leave-one-out scores are controlled, in this one function. The profile is the general lesson: the brief advised the
neighbours' `-O2` with the function's own `-mips1`, where an `ldc1` cannot come out; `neighbour_levels.finding` now
puts in the instruction set the target shows.
