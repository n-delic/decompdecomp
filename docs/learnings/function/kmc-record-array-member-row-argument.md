---
title: KMC builds a record member's constant row as `la SYM+a; addu; addiu b`, so `la SYM+a+b` was a flat member
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-23
---

A 294-instruction N64 collision test (a car's four corners against four trigger zones, `gcc-2.7.2-kmc -G0 -mips3
-mgp32 -mfp32 -O2`). The zones are one array of 0x174-byte records; m2c's draft read every member as
`*(s32 *)((u8 *)D_X + var_s4)` over eighteen neighbour symbols, with `var_s4 += 0x174` beside the counter, and the
wrong widths (the target uses `lwc1`, `lb`, `lbu`, `sb`, `sh`). The function's matched caller has the same corner loop.

The source change, and the measured result before and after (app judge-worker, confirmed with `compile_and_diff`):
1. One `extern Zone Z[];` with the members at the symbols' offsets and the target's widths, the goto loops as two
   `for` loops indexed `Z[i].member`, the caller's car record and its loop shape: 15019 -> 465.
2. The last row: a call argument that the target builds as `lui/addiu $t0, SYM+4; addu $a2, $s0, $t0;
   addiu $a2, $a2, 0x24`, where `Z[i].pos` (a plain `f32 pos[3]` at +0x28) gives `la SYM+0x28; addu`. The member
   is a row of a two-dimensional float array that starts at +4: `f32 pts[4][3];`, the argument `Z[i].pts[3]` and the
   reads `Z[i].pts[3][k]`: 465 -> 0. In the same function `Z[i].mat[2]` (`f32 mat[3][3]` at +0x34) comes out the same
   way, as the loop's giv of `&Z[i].mat` plus `addiu 0x18`.

Failed experiments that would otherwise be repeated: a nested record at +4 holding `pos` at +0x24 (`Z[i].body.pos`)
made `&Z[i].body` a loop giv of its own, took `$fp` and shifted every saved register (far worse than 465).

What is controlled evidence and what is one function: one function. That an address-of a constant row of an array
member adds the row offset after the base sum (and a plain member's offset folds into the symbol) is read from these
two arguments only, not checked in the compiler source: a hypothesis. Rule of thumb from it: an `addiu b` after the
`addu` of a record address means the member starts at the symbol's offset and `b` is a row (or element) index into it.
The rewrite is on the repair list (extends `stepped_offset_row_record`).
