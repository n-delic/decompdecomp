---
title: a float literal added after an if/else pick is a local both arms set (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function looked like and the exact compiler and flags: a 29-instruction N64 actor setter, KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2`. It refreshes the actor's display state, picks one of two float globals by the
actor's group nibble (`lwc1 $f0` in each arm), adds 117.0, truncates into a halfword field and refreshes the actor.
The saved best (m2c's `if (!(flags & 0xF)) v = A; else v = B;` then `do { p->y = (s16)(s32)(v + 117.0f); } while (0);`)
was at 20 with only float registers wrong: the picked value in `$f2`, the constant in `$f0`, `add.s $f0, $f2, $f0`
where the target has `add.s $f0, $f0, $f2` and the constant in `$f2`.

The source change, and the measured result before and after (scores, the judge used): the literal held in a local that
both arms set, `if (c) { v = A; k = 117.0f; } else { v = B; k = 117.0f; }` and `v + k` after the join: 20 -> 0
(`fast_judge.py`, then the app recorded the match). Why, read in the compiler's source: local-alloc.c `combine_regs`
ties an insn's output only to a block-local operand that dies there; the picked value is set in two blocks (global),
so as a literal the add's result ties to the constant and local-alloc gives that quantity `$f0` before global.c colours
the picked value, which then conflicts and gets `$f2`. Set in both arms the constant is a global pseudo too; the sum
alone takes `$f0` in local-alloc (and the truncation's scratch `$f2`), global.c gives the value `$f0` (born where the
sum is) and the constant `$f2`, and jump2 cross-jumps the arms' identical `lui $at, 0x42ea; mtc1 $at, $f2` tails back
into the join. decomp-repair rule `float_literal_pick_arm_local` (PR #4007) writes it; its child from the saved best
judged 0.

Failed experiments that would otherwise be repeated:
- The ternary inline, `p->y = (c ? B : A) + 117.0f;`: 10. fold distributes the add and the truncation into both arms,
  and the truncation result set in two blocks conflicts with the `$v0` its pattern clobbers: `mfc1 $v1`.
- A join copy `w = v;` before the add (in or out of a `do { } while (0)`): 20. cse merges it (`make_regs_eqv` keeps
  the old register unless the new one lives past cse's block); a fence around the copy only defeats the first cse,
  cse2 (after loop.c) ignores loop notes and merges it anyway.
- The constant as a local set once before the `if` or at the top: 655 to 1002 (its `lui; mtc1` above the branch, or a
  saved `$f20` across the call). The sum (not the constant) in each arm: 30 (the value tied to the sum, scratch `$f0`).
- `v += 117.0f`, `117.0f + v`, s32/s16 temporaries, the other branch polarity: 20 to 375.
- Other profiles on the saved best: SN 2.7.2 0001/0004/0006 1055 to 1700, KMC -O1 40, -mfp64 30.

What is controlled evidence and what is one function: one function, exact judge. The allocator reasoning is read in
the gcc-2.7.2 source and agrees with the `.lreg`/`.greg` dumps of each variant; the store fence the saved best already
had is still needed (without it the store is scheduled after the call's argument copy, 125).
