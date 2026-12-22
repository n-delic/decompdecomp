---
title: An inner while that steps its counter last, reset in the outer do, is a for (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 78-instruction N64 menu routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) that clears the lowest set bit of a
save-slot mask, four bits at a time, in an outer `do { } while (mask != 0)`. The target enters the inner loop straight at
`srav $v0, $s0, $v1` with no test, keeps the test at the bottom (`slti; bnez; srav` with the next shift in the delay
slot), takes the bit-zero arm with `beql ...; addiu $v1, $v1, 1`, and clears the counter in the outer loop's back-edge
delay slot (`bnez $s0, <srav>; move $v1, $zero`). The saved best (530) had m2c's shape,
`i = 0; do { while (i < 4) { if ((s0 >> i) & 1) { s0 &= ~(1 << i); break; } i++; } ...; i = 0; } while (s0 != 0);`,
whose while keeps a `j` to its bottom test.

The source change, and the measured result before and after (scores, the judge used):

1. The counter's two clears written once at the top of the outer body, `do { i = 0; while (i < 4) {..} ..} while (..)`:
   530 -> 260 (decomp-repair rule `rotated_inner_counter_reset`, already on main).
2. That clear and the body's last `i++` written as the loop's `for` header, `for (i = 0; i < 4; i++) { .. }`: 260 -> 0
   (`fast_judge.py` and the app's judge). The for's start belongs to the loop, so jump.c copies the exit test above the
   body and cse folds it against the constant start: the body is entered straight. decomp-repair rule
   `counter_while_tail_step_for` (#4189) makes this step.

Writing the `for` straight from the saved best (no outer `i = 0;` left) is the same source as the two steps together.

Failed experiments that would otherwise be repeated:

- A bottom-tested inner `do { ..; i++; } while (i < 4);` with `i = 0;` at the top of the outer body: 1836. cse knows
  `i == 0` on entry and peels the first iteration (`andi $v0, $s0, 1` before the loop, a frame 8 bytes larger).
- `while (s0 != 0) { for (..) .. }` as the outer loop: also 0 (the entry guard `if (s0 != 0)` folds the duplicated test).
- `for (; i < 4; i++)` with the clears left before the outer `do` and at its end: 270.

What is controlled evidence and what is one function:

One function. The rotated-clear-then-for chain is a two-step permuter path; each step improves alone (530 -> 260 -> 0).
