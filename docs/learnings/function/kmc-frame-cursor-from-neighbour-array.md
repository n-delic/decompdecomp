---
title: A cursor m2c starts at one frame array and reads 0x30 past it is the next array indexed by the counter (KMC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 135-instruction N64 visibility test (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile). A
callee fills a `u16` index array on the stack; a counted loop looks up an 8-byte packed vertex per index, scales it,
subtracts a position, transforms it with a matrix call into a three-float result and returns 1 when the result lies
inside a box. The frame is `f32 d[3]` at 0x10, `f32 p[3]` at 0x20, `f32 out[3]` at 0x30, `u16 idx[16]` at 0x40.
The target's loop reads `lhu $v0, 0x30($s0)` with `$s0` started from `$s5 = $sp + 0x10` (d's address, also the
matrix call's argument) and stepped `addiu $s0, $s0, 2` in the `bnez` slot: loop.c reduced `&idx[i]` to a giv and
combined it with the invariant `&d`, so the cursor sits on d and reads 0x30 past it. m2c writes that back as
`var_s0 = sp10; ... M2C_FIELD(var_s0, u16 *, 0x30); var_s0 += 2;` and declares the buffer a scalar (`s32 sp40`).
The scale is a double in rodata (`D_800D8C90`, 0x3FA0000000000000) loaded once into `$f20` after the loop's guard.

The source change, and the measured result before and after (scores, the judge used):

Written from the target as typed C (3009 saved best -> 0, the app's judge):
- the cursor read is `idx[i]` on `u16 idx[16]` (16 entries: the size puts the saved registers at 0x68 in a 0x98 frame);
  with the cursor kept, everything else exact: 1290 (m2c names) or 585 (my names), 0 without it;
- the double is the literal `0.03125` (or `extern const f64`): a constant-pool load is unchanging memory, so loop.c
  hoists it past the call into `$f20`. Read as a plain `extern f64` in the loop: 489 (reloaded every iteration, no
  `$f20` save). Held in an `f64` local set before the loop: 310. A local set inside `if (n != 0)` before the `for` gives
  a second `beqz` (640);
- a plain `for (i = 0; i < n; i++)` with one `&&` test of four compares. Its pre-test form keeps 8 frame bytes a
  `do { } while (++i < n)` drops, and it gives the target's delay slots (`bc1fl`/`bc1f` with the counter's step, a
  `nop`, then `sltu` in the last test's slot); m2c's `for (;;)` with `goto block_9/block_10` and a flag: 1740;
- the matrix call's result is one `f32 out[3]` (the saved best had `f32 sp30; s32 sp38`, a float compared as an int).

Library: `double_literal_global` closes the inline global (489 -> 0); `double_literal_global` > `loop_float_literal_inline`
closes the hoisted local (310 -> 0, as a lookahead pair); `out_vector_scalar_homes` merges `f32 sp30, sp34, sp38`
(752 -> 0). No family rewrites the cross-array cursor (all families uncapped: 1290 -> 585 -> 545 by scaffolding);
repair request 1797947712-3059. Nor does any family (or `clean_rewrite`) rebuild the `for` from m2c's delay-slot ladder
(`i += 1` copied to both paths of the first test, `flag = i < n` from the last test's slot; uncapped 1740 -> 1096);
repair request 1797947975-eabb.

Failed experiments that would otherwise be repeated:

- `i++` in both arms of the first test pair (to copy the delay slots by hand): the counter stops being a biv, no giv
  cursor, 2181.
- `do { } while (++i < n)` inside `if (n != 0)`: right guard, but the frame is 8 bytes smaller and every branch takes
  the step as `bc1fl` (780 with the index array grown back).

What is controlled evidence and what is one function:

One function, verified by the app's judge (byte-identical, linked). Each "alone" score above is one edit undone from
the exact source, judged with the standalone judge.
