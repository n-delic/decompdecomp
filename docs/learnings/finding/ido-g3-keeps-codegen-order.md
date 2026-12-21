---
title: IDO -g3 keeps independent instructions in the code generator's order (call constants a0 first, $ra restored last)
kind: finding
compiler: ido-7.1 -O1, ido-7.1 -O2, ido-5.3 -O1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- A 55-instruction sound-slot starter in an N64 game, `ido-7.1 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`,
  stuck at 20. Two rows differed, the constants of the first call `f(6, 2)`: the target has
  `addiu $a0,$zero,6; jal; addiu $a1,$zero,2`, ours loaded `$a1` first and put `$a0` in the delay slot.

The rule:

- `cc -S` shows ugen writes `li $4,6; li $5,2; jal` either way; the final order is the assembler's. Without `-g3` the
  scheduler swaps the two constants when both argument registers were just stored to their homes in the same block (the
  parameters `$a0` and `$a1`). With `-g3` they stay as written, and the last one fills the delay slot.
- The other tell is the epilogue: with `-g3` the result's load (`lw $v0, x($sp)`) stays before `lw $ra`; without it
  `lw $ra` is moved up, often into the load's delay. At `-O2` a parameter's copy (`move $a2,$a0`) also stays first.
- So the difference is order only: same instructions, registers and frame. `-g` is another thing: IDO then drops the
  `-O` level (`-g -O1` and `-O1 -g` build as `-g`). At `-O0`, `-g3` changed nothing.

Measured result (score before -> after, and which judge):

- The 55-instruction function: 20 -> 0 with `-g3` added and no C change, in the app's judge (an exact
  `compiler_experiments` trial, applied to this function only). `ido-5.3 -g3 -O1 -mips1` scored 0 too.
- Isolated judge, other open near-misses of the same game, their saved C as it stood with `-g3` added to their own
  flags: 11 of the 16 that were judged were exact (20, 60, 70, 70, 120, 160 five times, 180 -> 0).
  Two stayed the same (25, 120) and three got worse (45 -> 340, 60 -> 160 twice), so it is per function.
- Four other N64 games have about 2,200 matches recorded at `-O2 -g3`.

What did not work, so nobody repeats it:

- 40 spellings of the call at `-O1` without `-g3` left it at 20 or worse: 28 pairs of parameter types in a prototype, varargs, line breaks between the arguments, the call as an initialiser or inside the `if`, casts of the result.
- On a small program that reproduces the swap: `do { } while (0)`, a label, `if (1)`, `while (1) { break; }`, a one-case
  `switch`, comma and conditional expressions, K&R parameters: the same order every time. A constant in a local changes
  the frame instead.

The app: `app/opt_levels.py` lists the `-g3` twins with the `-O` levels, so the profile probe of the Deep Permuter and
the autopilot judges them for every IDO function. No repair family: there is no C edit to propose.
