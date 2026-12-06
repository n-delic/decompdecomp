---
title: cse2 dead backedge label
kind: finding
compiler: SN64 GCC 2.8.1 (cc1n64), -G0 -mips3 -O2
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

Code after an `if` (an `else` arm's tail `if`, or the join after `if (flag == 0) { start(); flag = 1; }`) where the
target rebuilds constants and addresses (`lui %hi(count)`, `addiu table`, `li 1`, `addiu $s1,$sp,0x40`) that ours
keeps in saved registers from before the `if`, with no extra test or label in the target. SN64 GCC 2.8.1,
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float` (`-mfp64`; the second function also needed `-mfp32`).

The source change, and the measured result before and after (scores, the judge used):

cse (gcc-2.8.1 cse.c) ends an extended block at a CODE_LABEL that still has a jump, and follows a jump around a
skipped block (skip-blocks) only into a one-use label. A label right before the code plus a dead back edge after it
gives the label a second use: `do { k = 0; } while (0); if (k) goto L;`. The first cse stops at the fence's
NOTE_INSN_LOOP_END, so it cannot fold the goto; the rerun cse (cse2, after loop) ignores loop notes, still sees the
label when it computes the block (so the code after it starts fresh), then folds the goto, and jump_optimize deletes
the label before flow: nothing of it reaches the output. The program is unchanged (the goto never runs); it is
scaffolding.

- A 1006-instruction asset loader (app judge): palette `if` moved into the `else` arm after a fenced counter update,
  `pal:` before it, the dead back edge after the `if`/`else`: 775 -> 25. Then the counter update `G += x` split with
  its load four `do { } while (0)` deep and its store two deep (local-alloc's loop-weighted priority puts the `%hi`
  pseudo first, `lui $v0; lw $v1; lw $a0; addu $v1; sw $v1`): 25 -> 0.
- A 2433-instruction menu drawer: a label after each of six `if (D == 0) { f(3); D = 1; }` guards and a dead back
  edge at the end of each enclosing block, all six together: 2401 -> 20; per-function `-mfp32`: 20 -> 0. Any single
  guard alone was worse (1395..2841).

decomp-repair families: `dead_backedge_label` (both shapes), `global_update_weight_split` (0.6.670).

Failed experiments that would otherwise be repeated:

A redundant `if (flag)` (memory or a register copy) around the code gives the boundary but keeps a test the target
lacks (476, 385); jump threading cannot remove it (a memory operand, or the A arm's unconditional jump). Two `if`s
on a register local get threaded before cse1 (1065). A one-trip loop around the code (`do { ...; k = 0; } while (k)`)
is a real loop to loop.c, which hoists the constants out and cse2 merges them again (1225). Whole-statement fences,
temps, `=` vs `+=`, pointer and cast spellings of the counter update left its registers unchanged.
`-fno-rerun-cse-after-loop` fixes the palette but breaks a loop preheader copy that needs cse2; no other flag helps.

What is controlled evidence and what is one function:

Two functions in one game, both judged byte-identical in the app; the mechanism was read in the gcc-2.8.1 source
(cse.c cse_end_of_basic_block / cse_basic_block, toplev.c pass order) and checked in the `.cse`/`.cse2` dumps
(block lists change exactly as described). Not tested on other compilers.
