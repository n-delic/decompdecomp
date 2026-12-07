---
title: A long && state filter: one test as its own nested if keeps GCC from pairing it
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

An N64 player-input handler (356 instructions) under gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. It starts with a
filter on the actor's state: eight `state != K` tests, a global flag `== 0`, then `state != 0xA00`. The target pairs the
eight state tests as `xori; sltu; xori; sltu; and; beqz` (four times), then tests the global with its own `lh; bnez` and
the last state with `li; beq`. The function's saved profile was plain `-O2`; 8 of 8 deciding matched neighbours used
`-O2 -g`, and the per-function profile was changed to that.

The source change, and the measured result before and after (scores, the judge used):

- m2c draft under `-O2`: 3695; the same C under `-O2 -g`: 2485 (fast_judge, the app's judge).
- Plain C written from the target (typed input record, real `if`/`else if` ladders, the counter tail written once after
  an `if (state == 0) ... else if (state is 1/2/3) ... else return;`): 910 under `-O2 -g` (2960 under `-O2`).
- The only remaining rows: GCC had paired `D_80125AEA == 0 && state != 0xA00` into one `and`. Writing
  `if (... && state != 0x1100 && D_80125AEA == 0) { if (state != 0xA00) { ... } }`: 0, byte-identical. Applied with
  `suggest` (compiler and flags for this function only).

The cut is a permuter step: decomp-repair `andif_chain_split` offers the condition split at each top-level `&&` of an
`else`-free `if` with three or more conjuncts (`nested_guard` only handled exactly one `&&`).

Failed experiments that would otherwise be repeated:

- Tuning m2c's `(a != X) & (b != Y)` spelling under `-O2`: the profile, not the spelling, was most of the score.
- The previous sessions' variants stayed at 3695 for 68 attempts under the wrong profile.

What is controlled evidence and what is one function:

One function. The pairing rule (fold-const.c turning cheap adjacent `&&` operands into a branch-free `&`) is a
hypothesis read from the output, not traced in the compiler source.
