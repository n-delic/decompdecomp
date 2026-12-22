---
title: A guarded do-while from a zero counter is a while; a compare anded with a flag is staged (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 102-instruction N64 track-segment sum (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2). It walks segments with a call,
counts with `s0 += (seg == mark) & flag`, and adds a float term unless `seg == mark && s0 == count`. The saved best
(731) differed in three places:
- the frame was 8 bytes too small (`addiu $sp, -0x38` against `-0x40`, every save slot shifted);
- `(a0 == x) & s1` was a branch over the flag (`bne; move $v0, $zero; andi $v0, $s1, 1`) where the target has
  `xor; sltiu; and $v1, $v1, $s1`;
- the skip branch `beq $s0, $v0` went to the reload of the count, where the target sends it to the bottom test's
  `bnez` with `slt $v0, $s0, $v0` in its delay slot.

The source change, and the measured result before and after (scores, the judge used):

Two edits, scored with `fast_judge.py`; the app recorded 0 (`compile_and_diff`).

| edit | alone | together |
| --- | --- | --- |
| `temp = (a == x) & s1;` as `temp = (a == x); temp &= s1;` (or a fresh local for the compare) | 731 -> 126 | |
| `s0 = 0; ..; if (G > 0) { do { .. } while (s0 < G); }` as `while (s0 < G) { .. }` | 731 -> 605 | 0 |

With the compare staged, the frame and the delay slot were left. The `while` fixed both: GCC 2.7.2 copies a while's
exit test above the loop. That copy leaves a pseudo that takes the 8-byte slot the target has. In the target the skip
branch also goes to the bottom test with the `slt` in its slot (hypothesis: reorg takes it from the copied test's
layout; not confirmed in reorg.c).

decomp-repair #4213: `compare_flag_and_stage` (new rule) and `guarded_member_counter_while` (two new sites for a zero
counter under a `B > 0` / `0 < B` guard). Both edits are each better alone, so a greedy chain finds them in either
order.

Failed experiments that would otherwise be repeated:

- prove_chain `--families all` reached 110 through `late_constant_local` then `dead_local_stage`. That staged the
  compare in a reused `late_zero = 0` local that was a constant before the loop. Its stack slot happened to fill the
  frame hole, so it was scaffolding, not the source.
- `temp = s1 & (a == x)` (operands swapped, one statement): 605 under the while, no better than unstaged.
- The `continue` form (`if (a == x && s0 == G) continue;`) inside the guarded do-while: 126, no change.

What is controlled evidence and what is one function:

One function. Every edit is from the saved best, measured alone and together.
