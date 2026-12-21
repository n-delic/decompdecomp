---
title: IDO -O1, stack rows only, the frame larger than ours: unused locals above the first spXX home, or unread scalars in the way
kind: function
compiler: ido-7.1 -O1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- Three neighbouring functions of an N64 game, `ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. Their
  saved C (136, 136 and 245 without `-g3`) scored 16, 16 and 27 once `-g3` was added (finding/ido-g3-keeps-codegen-order.md).
  Every row left was a stack offset: `addiu $sp, $sp, -0x48` against `-0x20`, `sw $a0, 0x48($sp)` against `0x20($sp)`.
- Twins, 108 instructions: the only locals the code uses are `s16 sp1E; s16 sp1C;`, right where the target has them.
  The frame's top is at 0x48, so 40 bytes between 0x20 and 0x48 belong to locals the function never uses.
- The third, 138 instructions: `sp3C` and `sp38` at the top of a 0x40 frame, `sp18` at the bottom, 28 unused bytes between.
  The draft declared three scalars nothing reads (`s32 __repair_unused_frame_0; f32 temp_ft4; f32 temp;`) before them.

The source change, and the measured result before and after (scores, the judge used):

- Twins: `s32 pad[10];` declared before `s16 sp1E;`, 16 -> 0 each.
- Third: the three unread scalars dropped and `s32 pad[7];` put between `sp38` and `sp18`, 27 -> 0. A `do { } while (0)` around
  one store made no difference (0 with it and without it).
- All three are recorded as matched by the app's judge, each from an exact `compiler_experiments` trial.
- decomp-repair `ido_sp_frame_gaps` now makes these edits. It reads the frame's size from the target's code, so the first
  home has a neighbour above it too (the frame's top), and it offers each layout without the unread scalars first.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` under the `-g3` profile stopped at 16 and 27 with 400 children judged: the family filled
  holes only between two `spXX` locals, and kept the unread scalars, whose homes make the frame larger again.
  `frame_gap_scaffold` answers the twins' symptom, but the app runs it for KMC GCC only.
- `prove_chain.py --flags=-g3` judges under `-g3` alone (the twin's start read 5443, not 16): give it the whole flag set.

What is controlled evidence and what is one function:

- The scores are of these three functions. That the original had one array there is not known: only the unused bytes are
  (they could be several locals, or a struct), so the pad's type and name are scaffolding.
