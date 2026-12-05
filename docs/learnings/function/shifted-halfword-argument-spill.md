---
title: shifted halfword argument spill
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 282-instruction N64 menu routine, SN GCC 2.7.2 `-G0 -mips3 -O1 -mgas -meb -mhard-float`. Saved best 60: one
reordered row. The target computes `addiu v0,s5,-10; sll v0,v0,16; sw v0,0x2c(sp); addiu s5,s5,-8` before a loop;
ours put the `addiu s5,s5,-8` before the `sll`. The C was `v = (x - 0xA) << 0x10; y = x - 8;` with a use
`f(p, (s16) (v >> 0x10), 0)` inside the loop, `f` prototyped with an `s16` parameter.

The source change, and the measured result before and after (scores, the judge used):

The `s16` argument is re-extended (`sra; sll; sra`). loop.c hoists the recomputed `sll` (cond-forces the `sra`) to
the end of the preheader, and combine folds the definition's own `sll` into the hoisted one, so the shift sits after
`y = x - 8`. (The first scheduler keeps the order it is given here.) Two edits, judged with fast_judge (the app's
judge), then confirmed by the app (recorded matched):

1. Pass `v >> 0x10` through an unprototyped callee, `((s32 (*)()) f)(p, v >> 0x10, 0)`: only the `sra` is left in
   the loop and the `sll` stays in place, but 60 -> 845: the expander reuses `v` for `x - 0xA`, `v` has two sets, its
   priority rises and it takes `$s7`, spilling the `s16` loop value instead.
2. Compute the operand in a block local: `{ s32 t = x - 0xA; v = t << 0x10; }`. Alone 60; with 1: **0**.

decomp-repair `shifted_arg_spill_split` emits both together as its first child (0 from the saved best).

Failed experiments that would otherwise be repeated:

- `do { } while (0)` fences around either statement, swapping them, `y = x - 8` moved to the loop top or before the
  inner loop (709, the subtraction stays in the loop), `v` spelt with `u32` casts, `* 0x10000`, or `v <<= 16`
  separately: all 60 or worse.
- Reusing an existing local (`temp_a1`, `var_v1`) for `x - 0xA` instead of a new one: 15 (the local's other uses
  tie its register to `$a1`); only a fresh block local gave 0.

What is controlled evidence and what is one function:

One function. The loop/combine mechanism is read from the cse, loop and combine dumps (`passes.py`); SN's 2.7.2
source is not published, so the explanation is a hypothesis.
