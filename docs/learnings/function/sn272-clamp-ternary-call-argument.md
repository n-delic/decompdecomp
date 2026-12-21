---
title: a clamp done in a draw call's argument is an assignment-armed ?: with the zero arm first (SN GCC 2.7.2)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu routine (242 instructions) that fills seven save-list rows, then draws two arrow sprites whose colour
fades. Under each `blez`/`beqz` guard the target sets up the sprite call's stack arguments, then
`slt $v1, $a2, $s0; bnez $v1, L; subu $s0, $s0, $a2`, the fall-through `move $s0, $zero; j; sw $zero, 0x28($sp)`
and at `L` `andi $v0, $s0, 0xFF; sw $v0, 0x28($sp)`: the clamp of the fade value happens in the middle of the
argument stores, and its zero arm stores the argument as `$zero`. Saved under `sn-n64-272-0004`; it matched only
under `sn-n64-272-0006 -O2`.

The source change, and the measured result before and after (scores, the judge used):

A plain rewrite from the target, with the clamp as a statement before each call
(`if (gFadeAlpha < alpha) { alpha -= gFadeAlpha; } else { alpha = 0; } queueSpriteDraw(..., alpha, 0);`), 4120 under
0006 (6457 under 0004). Two stores of constants in the other order: 4080. The clamp inside the argument,
`(gFadeAlpha < alpha) ? (alpha -= gFadeAlpha) : (alpha = 0)`: 600, every row right but `beqz` for `bnez` and the arms
swapped. The same `?:` written the other way round, `(gFadeAlpha >= alpha) ? (alpha = 0) : (alpha -= gFadeAlpha)`: 0
(fast_judge, then the app's exact `compiler_experiments` trial applied with `suggest`). The callee's parameter for
that argument declared `u8` gives the `andi 0xFF`. The earlier clamp of the same value, a plain statement before the
calls, stays an `if (gFadeAlpha < alpha)` statement.

GCC 2.7.2 lays the first arm of a `?:` out as the fall-through, so its orientation picks the branch sense; the
decomp-repair rules `clamp_assign_call_argument` (#3952) and `ternary_orientation_flip` (#3951) now propose both steps.

Failed experiments that would otherwise be repeated:

The saved best (12124) was m2c's draft tuned under 0004 with phantom locals and fences; it was not used.

What is controlled evidence and what is one function:

One function, two call sites that each needed the same spelling. The branch-orientation effect of `?:` arms is the
general compiler behaviour; that the clamp sat in the argument is this function's source.
