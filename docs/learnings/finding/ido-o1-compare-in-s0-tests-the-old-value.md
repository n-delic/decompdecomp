---
title: "IDO -O1: a compare left in $s0 instead of $at means the test read the value before its own step (x-- < K)"
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the code looked like: two N64 functions of 103 and 104 instructions, a timed screen loop and an animation stepper. The
target compares into a saved register and steps the variable afterwards, from the same loaded value or a second load:

- `lw $t6; slti $s0, $t6, 0x10; addiu $t7, $t6, -1; beqz $s0; sw $t7` (then `bnez $t7`), and
- `lw $t6, 8($t4); lw $t7, 8($t4); sltu $s0, $t6, $t5; xori $s0, $s0, 1; addiu $t1, $t7, 1; beqz $s0; sw $t1`.

m2c writes the step first and tests the new value (`x -= 1; if ((x < K) && (x == 0))`): a wrong program, compiled with the
compare in `$at` and no `$s0` in the prologue.

The source change, and the measured result (the app's judge):

- `if ((x-- < K) && (x == 0))`: 1049 -> 622, then 0 with the frame's one unused word declared where the target has it.
- `if (p->count++ >= limit)`: 1796 -> 172, then 0 without a guessed pad and with a pointer member stepped by 8 bytes, not
  8 elements.

The compare's `$s0` is the sign to look for: a frame that saves `$s0` in an `-O1` function with no `register` variable has a
`switch` or a compare whose operand has a side effect.

Failed experiments: none worth repeating. `prove_chain --families all` from the drafts stopped at 996 and 1537.

What is controlled evidence and what is one function: two functions, each step scored alone; why ugen needs a register that
outlives the store is a hypothesis. decomp-repair rule `ido_step_after_tested_value` (#3917) makes the change only where the
target has the `$s0` compare followed by the step.
