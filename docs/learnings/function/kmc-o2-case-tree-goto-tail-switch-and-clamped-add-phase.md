---
title: KMC -O2 three-case compare tree with goto tails is a switch, and m2c's split clamped add is one variable
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 56-instruction N64 leaf that reads one RGBA5551 word from a table, splits out three 5-bit fields, steps one of them by
a delta chosen by a channel number (1, 2 or 3), clamps it to 0..31 and writes the word back with the low bit set. KMC GCC
2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own profile. The target tests the middle case first
(`addiu $v0, $zero, 2; beq $a1, $v0`), then `slti $v0, $a1, 3`, then `beql` on 1 and on 3, each arm a `beql` whose
delay slot already does the `addu` of the step, and the clamp to 0 as `nor; sra 31; and`. m2c writes the switch as a
compare tree whose leaves `goto` a label at the end of the middle arm, with its copy of `arg0 * 4` on every path, and
every channel as two variables (`x_2 = x + d; ... x = x_2 & ((s32) ~x_2 >> 0x1F);`). The saved best at 1480 was that
tree after a search had mangled it (empty `if (arg1 != 1) { } else { ... }` arms, an `int flag`): 1895 library children
of the pinned release, uncapped, found nothing better.

The source change, and the measured result before and after (scores, the judge used):

The plain `switch (arg1) { case 1: ...; break; case 2: ...; break; case 3: ...; break; }`, one local per field read in
the target's order (0xF800, 0x7C0, 0x3E), each arm `x += d; if (x >= 0x20) x = 0x1F; if (x < 0) x = 0;`, was exact on the
first compile (`fast_judge.py`, then the app's judge: 1480 -> 0). From m2c's draft, one edit at a time:

- draft 2050 -> the switch 510 (decomp-repair rule `case_tree_goto_tail_switch`, #4267);
- the split `x_2` merged into `x` alone on that: 295 (rule `clamped_add_phase_merge`, #4267); the field order alone: 480
  (the library's `store_run_order`);
- both: 0. The `&= ((s32) ~x >> 0x1F)` mask and `if (x < 0) x = 0;` compile the same.

Failed experiments that would otherwise be repeated:

- Every module and rule of decomprepair 0.6.1137 on the saved best and on the draft: no child with a `switch`.
  `compare_tree_switch` takes only trees whose leaves return; `merge_disjoint_temporaries` refuses `x_2` because `x`
  is read again after it.

What is controlled evidence and what is one function:

One function. With the split `x_2`, GCC gives the stepped value a register of its own (`addu $v1, $t0, $a2` where the
target steps `$t0` in place); the field order decides which of `$v1`/`$a3` each field gets. Both are observations from
the judge's rows, not from the allocator's dumps.
