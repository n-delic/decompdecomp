---
title: cse swaps a parameter copy unless a real insn sits between; shared registers mean reused variables
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 585-instruction N64 menu draw (SN GCC 2.7.2, `-G0 -mips3 -O1 -mgas -meb -mhard-float`), saved best 140 with 28
register-only rows after weeks of agents. Target prologue: `move $s3,$a0; move $s5,$s3; lui $s2,%hi(menu)`; the
parameter (`$s3`) is read once in the first `if` and `$s3` is later the `s8` loop counter; `$s2` is later the
0x7F/0xFF colour local; the copy (`$s5`) is read everywhere else.

The source change, and the measured result before and after (scores, the judge used):

Each step judged with the app's judge-worker (fast_judge.py), the last one by `compile_and_diff` (matched, 0).

1. Later reads go through the copy, the copy typed like the parameter (`u32`), and the copy fenced
   `do { c = arg0; } while (0);`: the fence's NOTE_INSN_LOOP_END ends cse's block, so the first `if` keeps reading
   the parameter (cse.c `make_regs_eqv` would otherwise make the longer-lived copy canonical): 140 -> 135.
2. The sprintf argument written base first (`(&sym - 0x8D5) + idx * 0x134 + i * 0xF + 6`): 135 -> 80.
3. One block-scoped pointer per arm, initialised in one expression (local-alloc ties the product to it): 80 -> 45.
4. Registers shared between two roles in the target were one variable in the source: the menu pointer kept in the
   colour local (45 -> 25), the loop counter written as the parameter with `(s8)` reads (P now spans the loop and
   gets `$s3`), the capacity index product kept in an existing local (`var_a1`) instead of a function-wide temp
   (10 -> 0). A fresh local for the product added one insn to the loop and loop.c stopped hoisting the constant 1
   (threshold * savings * lifetime fell below insn_count: 220 vs 221).
5. With the parameter long-lived, cse_insn's "(set REG0 REG1)" rule rewrote `p = a0; c = p;` as `c = a0; p = c;`
   (it skips notes when it looks for the previous insn, so the fence does not stop it). A dead initializer of a
   later-assigned local before the fenced copy (`var_s2 = 0;`, deleted by flow) is a real insn between them and keeps
   the target's order: 40 -> 30. decomp-repair `param_copy_swap_guard`.
6. `setHudElementPos` called in each arm of the bank `if` instead of a shared `var_a1 >> 16` (the arms then load
   `$a1` directly): 30 -> 10.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` from the 140 best found no improving child in 400 judged. Grids over the prologue's
spelling (types of the menu pointer and count, statement order, fence position: 216 candidates) and over the
parameter/copy types and arm spellings (64) stayed at 45: the menu register came only from the variable reuse.
An empty `do { } while (0);` before the copy, or the copy after the sprintf block, does not stop the swap.

What is controlled evidence and what is one function:

One function. The cse swap rule and the loop.c threshold are read from the compiler source
(`sn64-gcc-2.7.2-source/cse.c` around "Special handling for (set REG0 REG1)", `loop.c` move_movables).
