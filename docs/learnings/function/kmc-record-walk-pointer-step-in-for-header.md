---
title: A record walk's pointer step belongs in the for header, not the do-while body (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-21
families: join_step_copy_collapse, lockstep_pointer_fold, counted_do_while_step_for
---

What the function (or case) looked like and the exact compiler and flags:

The function is an N64 racer-slot reset, 50 instructions, built with gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`. It
loops 11 times over 0x1C-byte records at `gRacerSlots + index * 0x2C8`. For each record it calls the record's callback at
+0x18 with the record, or, when the slot word at +8 is not negative, calls `setSlotTreeFlags(slot, 1, 3)` and stores -1
there. The counter is `s16`. The target keeps two loop pointers (`$s1` for the record, `$s0` for record + 8) and steps
`$s0` first, then `$s1` in the loop branch's delay slot. Its `bltz $a0` (which skips the call) takes `addiu $v0, $s2, 1`
from the join into its delay slot, and the fall-through runs the original.

m2c wrote two cursors (`var_s0 = var_s1 + 8`), `var_v0 = var_s2 + 1;` in each arm, and `var_s2 = var_v0; ... } while
(var_v0 < 0xB);`.

The source change, and the measured result before and after (scores, the judge used):

Scores come from the app's judge (`fast_judge.py`); the final source was confirmed by the app's `compile_and_diff` as
byte-identical.

| Source | Score |
| --- | --- |
| m2c draft | 620 |
| the per-arm copies collapsed into `var_s2++;` at the join, `while (var_s2 < 0xB)` | 155 |
| the second cursor folded into offsets from the first (`M2C_FIELD(var_s1 + 8, ..)`) | 115 |
| the do-while written `for (var_s2 = 0; var_s2 < 0xB; var_s2++, var_s1 += 0x1C)` | 0 |
| the same `for` with `var_s1 += 0x1C;` left at the end of the body | 765 |
| the `for` with both cursors kept (`var_s2++, var_s0 += 0x1C, var_s1 += 0x1C`) | 430 |
| typed `SlotEntry *e` do-while with `i++; e++;` at the end | 115 |
| typed `for (i = 0; i < 11; i++, e++)` (the matched source) | 0 |
| typed `for` with `continue` for the two early exits | 0 |

The steps only pay off together. The `for` header alone (with both cursors) is worse than the do-while (430 against
155), and the fold alone stops at 115.

A hypothesis, not checked in reorg.c: GCC 2.7.2 puts a loop-continue note before a `for`'s step expressions. With the
steps there, reorg.c fills the conditional branch's slot from the join (the target's `bltz; addiu $v0, $s2, 1`). With
the steps in the body, or in a do-while, it fills the slot from the fall-through (`li $a1, 1`), which matches
`unguarded_do_for`'s note on the same note. The pointer step written after the counter's in the header is also what puts
`$s1`'s step in the loop branch's slot and `$s0`'s before the test.

Failed experiments that would otherwise be repeated:

- The saved best (10) reached the step order with nested `do { } while (0)` scaffolding around the record pointer's
  step and fenced reads of the second cursor. prove_chain on it judged 400 of 866 children and none improved.
  Starting over from the draft was the way out.
- `next = i + 1` written in both arms and tested (`while (next < 11)`): 595.
- A `s32 slot` local for the slot read inside the else arm: 115, no change.

What is controlled evidence and what is one function:

The table is controlled: one function, one compiler, each row changes one thing against its neighbour. That the `for`
header's steps decide the branch's delay slot is one function's evidence. decomp-repair PR #3990 added
`join_step_copy_collapse` and two post-step sites to `counted_do_while_step_for`; with `lockstep_pointer_fold` they
chain from the draft to 0 (each step was checked with the built `decomprepair` and the judge). Inside a
`repair_generation` session, a rule run after another rule on the same source got the first rule's answer from the stage
cache, so a prove_chain naming both rules stopped at 115. That is repair request 1797894283-e712.
