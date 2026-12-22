---
title: Reads through an if/else-selected pointer are written in each arm (cross-jumped tails, KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 131-instruction N64 racer path-target picker (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`): a start point is
chosen from one of two point arrays by a `s16` slot parameter (`slot >= 0`: a track slot's points, else a global
array), indexed by a `s16` parameter, its x/y/z converted to float; then the nearest point of a path list between two
table bounds is searched, and the result (+2 in one play mode) is handed to the path-target setter. A 67%-similar
matched neighbour already declared the racer, path list and bound table records.

The target's tells: the index's `sll $v1, $a2, 16; sra $v1, $v1, 16` sits in BOTH arms of the slot test (the then
arm's `sra` in the `j` slot, the else arm's before its `lui; lw` of the global), and the `* 6` address sum and the
three `lh` loads come once after the join. The play-mode test is `lw; xori $v0, $v0, 0x6; beql $v0, $zero`.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's standalone judge (`fast_judge.py`), confirmed by `compile_and_diff`:
- m2c's `M2C_FIELD` draft, the saved best: 5404. Rewritten with the matched neighbour's record types and its bound
  table spelling (`col = tbl + rec->field; end = *(s16 *) ((u8 *) col + row);`): 1275 (the 2-D array spelling
  `D[row][col]` was 800 at the end, worse than 0).
- `if (gPlayMode == 6)` as `if ((gPlayMode ^ 6) == 0)` (m2c had it; the rewrite lost it): 1060. GCC 2.7.2 writes
  `== 6` as `addiu $v0, $zero, 6; bne`, never `xori`. decomp-repair rule `xori_tested_equality_xor`.
- `if (slot >= 0) { pts = A; } else { pts = B; } x = pts[index].x; y = ..; z = ..;` written as the three reads in each
  arm through the arm's own base, with no pointer local: 0. GCC 2.7.2 sign-extends a promoted `s16` parameter at each
  use, so each arm extends the index; the arms' address sums and loads are then identical and cross-jumping merges
  them after the join. Read through the selected pointer, the extension is done once at the join (`j` to join + 4,
  the `sll` copied into its slot). decomp-repair rule `selected_base_reads_into_arms`.

Failed experiments that would otherwise be repeated:

- The pointer with the index per arm (`pts = &A[index]` / `&B[index]`, or `A + index`): 2135-2350 (the arms' tails
  get different registers and are not merged).
- A ternary base `&(c ? A : B)[index]`: 2060. `slot < 0` first: 1300. `i = index;` in each arm: 1325-1330.
- The base in each arm and the reads through it in each arm (`pts = A; x = pts[index].x; ..`): 440.
- The library's `cross_jump_join_tail`: copies at most two of the reads and keeps the pointer (1720 at best).

What is controlled evidence and what is one function:

One function, each step judged and the final source recorded as matched by the app. The two rules reproduce their
steps exactly (their children are the hand edits). That GCC 2.7.2 extends a promoted parameter at each use is
read from the code it emits here, not from its source.
