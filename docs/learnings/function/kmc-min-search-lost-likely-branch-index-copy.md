---
title: A minimum search's returned index lost by m2c in a likely branch's taken path, and the search's frame pad
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 54-instruction N64 nearest-point lookup. It indexes an 8-byte record table by an `s16`
(`u16` count, then a pointer to `{s16 x, y, z, pad}` points) and keeps the smallest squared distance, starting from
`1e20f`, and the index that gave it. The update is `bc1fl L; addiu $v1,$v1,1` with `mov.s $ft1,$ft0; addu $t1,$v1,$zero;
addiu $v1,$v1,1` on the taken path. m2c dropped the `addu` copy, so its draft returned `unset_t1`. The saved best had a
search pad, `u8 __repair_frame[8];`, that stood in for the frame the missing copy would give (the target's frame is 8
bytes with nothing stored in it).

The source change and measurements (app judge, `fast_judge` and `compile_and_diff`):
- saved best: 402
- `unset_t1 = var_v1;` after `var_ft1 = temp_ft0_2;` (before `var_v1 += 1;`): 2, with a frame of 0x10 against 8
- and `u8 __repair_frame[8];` removed: 0
- the same thing written like the matched function just before it (a twin over another table): exact at once. That
  spelling has a `for (i = 0; i < count; i++)` loop, a row pointer `s16 *p = (s16 *)(table + i * 8)`, `best = i;` in the
  update, and `return (s16)best;`.

decomp-repair rules `lost_loop_index_copy` (the copy back, guarded by the target's `addu $dst, $ctr, $zero`) and
`search_frame_pad_drop` (the pad dropped when nothing reads it) reach 0 from the saved best in two steps (PR #4151).
On the raw m2c draft, `lost_loop_index_copy` alone gives 2045 -> 1645.

Failed experiments: the current library's 169 children of the 2-point state stayed at 2 or worse (no family drops the
search's own pad). Removing the m2c `if (0) goto` ladder changes nothing.

Controlled evidence: one function. A draft that returns an `unset_` register from a loop's compare arm is a lost copy
there, not an uninitialised local. Read the likely branch's taken path for it.
