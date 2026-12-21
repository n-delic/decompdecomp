---
title: a 0 passed as li $a3, 0 (addiu, not move) is a float argument in an integer register
kind: finding
compiler: IDO 5.3, -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function looked like and the exact compiler and flags: an N64 racing game's overlay function (301 instructions),
IDO 5.3 `-g3 -O1 -mips1`. It calls a function whose prototype m2c wrote as `s32 f(s32, s32, M2C_UNK, M2C_UNK, f32, f32)` and passes
`..., 1, 0, 0.0f, 0.0f`. The draft compiled to `move $a3, $zero`, but the target has `addiu $a3, $zero, 0`, and that was the
only difference (score 400).

The source change, and the measured result before and after: the fourth parameter declared `f32`, so `0` becomes `0.0f`.
When the first parameter is not a float, a float in the first four slots travels in an integer register, and IDO loads its
bits with `li`, which assembles to `addiu`: 400 -> 0. The callee confirms it: it stores `$a3` to its home slot and reads it
back with `lwc1`. Rule: when a constant 0 argument in `$a1`..`$a3` is `addiu $aN, $zero, 0` rather than `move`, try `f32` for
that parameter, and check the callee for an `lwc1` of the argument's home slot.

Failed experiments that would otherwise be repeated: `s8`, `u8`, `s16`, `u16`, `u32`, `s32` and `void *` for the
parameter all stay at 400. `(void *)0` does not compile under cfe. An unprototyped callee gives 2115.

What is controlled evidence and what is one function: one function matched (the judge, recorded at 0), with the callee's
`lwc1` read from its assembly. The lift step `farg` (try `f32` for each `M2C_UNK` parameter of an extern) is the
general form.
