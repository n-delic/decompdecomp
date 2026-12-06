---
title: A loop's constant local loses its saved register; a loop-head copy keeps it
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

An 875-instruction N64 menu drawer, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O1` (11 of its 12 matched neighbours use
-O1; under the project's -O2 the saved best was 43070). A one-iteration `for` loop draws rows at `y + i * 42` with
fourteen-argument calls whose constant stack arguments loop.c hoists into saved registers. The target keeps `0x4E` in
`$s2`, loaded by an `li` that sits after the hoisted `x + 0x14` and before the hoisted argument constants; an earlier
empty delay loop counts in `$s1`, the main loop's counter register.

The source change, and the measured result before and after (scores, the judge used):

- The saved -O1 best (80) counted the delay loop with the same local that later held `0x4E` (m2c's shared "phase"
  local), so that local was multi-set and kept a register, but the delay loop used `$s2`.
- Counting the delay loop with `i` and writing `y = 0x4E;` before the loop: 2695. `y` is now set once to a constant;
  local-alloc.c `update_equiv_regs` gives it REG_EQUIV and doubles its live length, so its priority (4*17/874) falls
  below the hoisted constants' (4*29/850) and reload rematerialises `0x4E` at every use.
- `base = 0x4E;` before the loop and `y = base;` as the loop body's first statement: 210. cse does not know `base`
  inside the loop's block, so the copy has no constant note and keeps `$s2`; reload still writes `li $s2, 0x4E` from
  `base`'s equivalence. The `li` is now the first hoisted movable.
- `xs = x + 0x14;` before the copy at the loop top (the arguments read `xs`): 0. loop.c hoists in loop order.
- decomp-repair `loop_head_invariant_copy` emits all three as its first child (80 -> 0 in one step).

Failed experiments that would otherwise be repeated:

Every form that keeps `y` a single constant set scores 2695 (`register`, other int widths, the set at the case start,
in the `for` init, in a dead earlier store, which flow deletes before counting sets). A literal `0x4E + i * 42` folds
into `addiu 0x4a` (4895). `y = 0x4E` inside the loop is propagated by cse into the first arm (6555). Identical-arm
sets and a 14-deep `do { } while (0)` ladder fix the register (82, 60) but not the `li`'s place. `y = x + 0x3E` at the
loop top keeps the register but emits `addiu $s2, $v0, 0x3e` (350).

What is controlled evidence and what is one function:

One function, judged by the app's judge worker under the -O1 profile and recorded matched by the app. The REG_EQUIV
doubling is read in local-alloc.c (`reg_live_length[regno] *= 2`) and seen in the `.lreg` dump (17 refs, 437 live in
flow, 874 in lreg).
