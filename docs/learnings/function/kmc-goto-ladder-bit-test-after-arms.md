---
title: a goto ladder's last test laid out after both arms, and a char table read as halfwords
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function of 146 instructions (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): a per-player rumble-pak update. A
countdown global gates it; under the pak mutex a loop over the players steps a per-player counter (wrapping at 10),
clamps a level, then either stops the motor (with retries through `osMotorInit`) or starts it. The choice is
`stop if (arg0 == 0 || level < 1 || (level < 10 && !(pattern[level] >> counter & 1)))`. The target lays it out as: the
`sltiu`/`slti`/`or` test, the stop arm, `slti level, 10; bnez -> T`, the start arm, and last `T: ... lhu %lo(pattern);
srav; andi; beqz -> stop; nop; j start; nop`. The loop is m2c's goto loop with explicit pointer and offset cursors
(nothing hoisted: no loop.c), and the frame is 0x38 where eight saved registers and the outgoing area need 0x30.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge-worker (`fast_judge.py`) and confirmed with `compile_and_diff`.

1. m2c's draft (saved best) 1788. It declared the pattern table `char T[]` and read it through `__base_T`/`__index_T`
   locals, which gives `lbu`; the target loads `lhu`. `extern u16 T[]; T[level]`, or the cast
   `*(u16 *)(__base_T + __index_T)` alone: 1648.
2. m2c structures the ladder as `if (A) goto L1; if (B) goto L2; if (!bit) { L1: stop } else { L2: start }`, which puts
   the bit test before both arms. GCC 2.7.2 keeps a goto's block where it is written, so the target's order is the
   source order: `if (A) { L1: stop } else { if (!(B)) goto test; L2: start } goto end; test: if (!bit) goto L1; goto
   L2; end:;` (or the same with `goto end` after each arm): 18. Only the frame's 8 bytes were left.
3. An unused `s32 pad[2];` (scaffolding for an 8-byte local area nothing reads): 0. The library's existing
   `late_constant_local` reaches 0 from the same 18 another way (`if (playerCount > late_zero)` with a zero local).

decomp-repair PR #4290 adds rules `byte_base_halfword_table_read` (step 1) and `goto_ladder_last_test_after_arms` (step
2); prove_chain from the draft now goes 1788 -> 1648 -> 18 -> 0. Before them it stalled at 1520 (from the draft) and
1380 (from step 1).

Failed experiments that would otherwise be repeated:

- A clean rewrite with index-form arrays, a `for` loop and `while` retry loops: 5283 (frame 0x40, loop.c hoists the
  `arg0 == 0` test and the table base into `$s7`/`$fp`, and the retry loops lose the target's out-of-line success arm).
- The goto layout of step 2 inside a `for`, `while` or guarded `do`/`while`: 1762-1868, the same two hoists. The target's
  loop is a goto loop.
- One condition spelled as `||`/`&&` either way round, or through a flag local: 1648, 3958, 1988, 2598. None moves the
  bit test after the arms.

What is controlled evidence and what is one function:

One function. That a goto's block stays where the source writes it is GCC 2.7.2's general behaviour without loop notes;
the frame's 8 bytes are not explained (an unused local or a constant local's slot both give them).
