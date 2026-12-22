---
title: a zeroed byte offset stepped in a do/while is the counter's product
kind: function
compiler: KMC GCC 2.7.2
evidence: controlled
date: 2026-12-22
---

A 22-instruction N64 leaf that copies a 3x3 float table into a matrix, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`.
The saved best (app score 10) had only two rows left: the preheader was `move $a2,$zero; move $v1,$zero;
move $a1,$a0`, the target's `move $a2,$zero; move $a1,$a0; move $v1,$zero`.

The source change: drop `off = 0;` and the two `off += 6;` steps and set `off = i * 12;` at the top of the body.
loop.c then reduces the offset itself, so its zero is a loop-made instruction and follows the destination pointer's
copy. 10 -> 0 (app judge).

Failed (isolated judge, same flags):
- the sibling's spelling, a `f32 *cursor` stepped by three and stored as `cursor[3..5]`: 680, the pointer is reduced
  with a bias (`addiu $v1,$a0,0x14`, stores at `-8/-4/0`);
- the same with a byte pointer or a record pointer stepped by 12 (three spellings, identical code): 680;
- `i * 12` written in every load with no `off` local: 1710, the loads become three walked pointers;
- `off = i * 12;` at the end of the body with `off = 0;` kept: 360.

decomp-repair rule `do_while_stepped_offset_product` (RetroReversing/decomp-repair#4453) makes the child from the
saved best: controlled on that source and its single-step `off += 12` form, one function.
