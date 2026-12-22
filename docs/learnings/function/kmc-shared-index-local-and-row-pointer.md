---
title: KMC GCC 2.7.2: a shared index local for T[r][i + 5] and a row pointer for the first read
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 306-instruction nearest track-point search in an N64 racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`):
three distance-squared loops over `Vec3s` points, a call that resolves the found slot through `&slot, &index`, then
reads of a row-by-slot halfword table, `s16 gSlotEntries[][0x28]`, at column `slot + 5` for two rows (one read in an
`else if` condition). The target computes `addiu $v1, $t0, 5` once and scales it (`sll $a1, $v1, 1`) for all three
reads, keeps the table's address in `$a3` and the reloaded slot in `$t0`.

The source change, and the measured result before and after (scores, the judge used):

The saved best was m2c's draft (5129): byte-offset casts on `void *` externs. A matched function reading the same
four globals already declares them as typed records (`TrackSlot *trackSlots`, `Vec3s *D_80142704`); written with
those and plain `for` loops: 795 at the first compile, frame right. Then, scored with the app's judge-worker
(`fast_judge.py`, same numbers in the app):
1. `T[r][slot + 5]` folds `+5` into the load's offset (`lh $a0, 0xa($v0)`): pointer_int_sum distributes `p + (i + k)`.
   One `s32 col = slot + 5;` before the first read, `[col]` in all three: 795 -> 50 (only `$a3`/`$t0` exchanged).
2. The first read through a row pointer, `rowp = gSlotEntries[racer->unk84E]; start = rowp[col];` (the later reads
   unchanged): 50 -> 0. `do { end = ...[col]; } while (0);` around the second read is exact too (library
   `parameter_read_scope`), but it is a fence.

What made the swap: the slot reload (5 refs, 42 live) and the table base (4 refs, 38 live) both had `$a3` free;
global.c gave it to the higher priority. The row pointer changes sched1's order and so the base's live length.

Failed experiments that would otherwise be repeated:

Reusing the outer loop's counter for the column (`j = slot + 5`, library `set_once_local_reuse`): 35, a dead end
(nothing in the library improves it, 924 children judged). A table-pointer local `tbl = gSlotEntries` (55-440), a
`row` local for `racer->unk84E` (50), `start`/`end` as `s16` (745-760), byte-offset spellings of the read (821: the
symbol folds into `%lo`), the reload in its own local or in `j` (55), and a separate `best` for later loops (no change).

What is controlled evidence and what is one function:

One function. The rewrite is now a rule: decomp-repair `subscript_sum_shared_index_local` (#4575) does step 1 and
`parameter_read_scope` reaches 0 from there (prove_chain, all families, uncapped). Retyping the draft from a matched
neighbour's declarations is on the repair list (1797965930-9632).
