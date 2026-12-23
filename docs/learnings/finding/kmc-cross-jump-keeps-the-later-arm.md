---
title: Which arm is written first decides the cross-jump and so bnel versus beql (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 403-instruction N64 text-plate renderer,
KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. Inside a loop over a table, a value of -1 skips a glyph (`x += 8`), any
other draws it and then steps `x` by 8 or 13. The target ends the step with `bnel $v0, $s0(8), L; addiu $a1, $a1, 0xd`
falling into a single `addiu $a1, $a1, 8` that the `beq $v1, -1` branch also jumps to. The C with the drawing arm first,
`if (glyph != -1) { draw; if (t == 8) x += 8; else x += 13; } else { x += 8; }`, gave `beql $v0, $s0; addiu 8;
j; addiu 0xd` instead (400, the only difference left), whichever way the inner test was written (`== 8`, `!= 8`,
`continue`, `goto`, a ternary: all 400 or worse).

Why: both versions reach jump2 with the same blocks, `bne t, 8 -> L13; x += 8; j Lcont; L13: x += 13; j Lcont;
Lneg: x += 8; Lcont:`. Cross-jumping (jump.c) compares the insns before an unconditional jump with those falling into
its label and keeps the copy that falls through, so the arm written last survives. With the `-1` arm last, the drawing
arm's `x += 8` is replaced by a jump to it, the `bne` becomes `beq t, 8 -> Lneg`, reorg predicts an `EQ` jump not taken
(`mostly_true_jump`), cannot use the fall-through `x += 13` and fills from the target with an annulled `beql`. With the
`-1` arm first (`if (glyph == -1) { x += 8; } else { draw; if (t == 8) x += 8; else x += 13; }`), the `-1` copy is the
one replaced, the branch stays `bne` (predicted taken), and reorg steals `x += 13` into a `bnel` and removes the jump.

The source change, and the measured result before and after (scores, the project judge): the arms of the outer `if`
written the other way round with the test negated: 400 -> 0. The library's `else_if_arm_swap` offers exactly this child.

Failed experiments that would otherwise be repeated: rewriting the inner step in every spelling while the outer arm
order stays (no change); a `do`/`while` outer loop with an explicit first test (3715, the loop pass then hoists less).

What is controlled evidence and what is one function: one function; the mechanism is read from the jump, loop and
jump2 dumps (`passes.py --save`) and GCC 2.7.2's jump.c and reorg.c. Rule of thumb: when a likely branch's slot holds
the wrong arm's step and two arms end in the same statement, try the other arm order before the inner spelling.
