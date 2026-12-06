---
title: compound shift in uv packing
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 303-instruction N64 display-list builder (two halves, each with a 3-pass loop packing texture coordinates as
`w1 = (s << 16) | (t & 0xFFFF)` from two float-to-int conversions), gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g.

The source change, and the measured result before and after (scores, the judge used):

App judge (fast_judge, confirmed by compile_and_diff):
- `su = (s32)u; su <<= 16; sv = (s32)v; w1 = su | (sv & 0xFFFF);` -> `su = (s32)u; sv = (s32)v; w1 = (su << 16) |
  (sv & 0xFFFF);` in both loops: 810 -> 90. The separate compound shift is its own insn on `su` and moves the
  conversions' schedule. Decomp-repair family `compound_op_into_use` (RetroReversing/decomp-repair#2703).
- `void f(Obj *objIn, ...) { Obj *obj = objIn; ...` -> the parameter named `obj`, the copy dropped: 90 -> 20 (the
  prologue's `move $t0,$a0` and `$s1` save order). Family `param_init_copy_drop` (same PR).
- Still 20: in both loops the target puts `(s32)v` in `$a1` (`mfc1 $a1; andi $v0,$a1,0xFFFF`), ours ties it to the
  `andi` result in `$v0`. local-alloc ties an input that dies in the insn to the output unless the input is not
  block-local or does not die exactly once (local-alloc.c `combine_regs`, `reg_n_deaths == 1`).

Failed experiments that would otherwise be repeated:

All 20 or worse: `sv` typed s16/u16/u32, `(u16)sv`, `sv & 0xFFFF` in the assignment, `sv &= 0xFFFF`, every order of
the loop body's statements (grid), a `w` temporary for the word, no float locals. Making `sv` function-scope (shared
by both loops) does give `$a1`, but then it is set twice, its conversion is no longer a "birthing" insn for sched1
(sched.c `birthing_insn_p` wants `reg_n_sets == 1`), and the loops' u/v float registers swap: 1530.

What is controlled evidence and what is one function:

One function. The two library families are unit-tested on made-up C and reproduce 810 -> 90 -> 20 when run with
`decomprepair run` on the saved source.
