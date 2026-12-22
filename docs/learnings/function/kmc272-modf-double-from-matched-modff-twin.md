---
title: a libm modf (double) is the matched modff twin widened, with 2^52 read from the target's rodata (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like and the exact compiler and flags: a 60-instruction leaf in an N64 racing game, the
libm `modf(double x, double *iptr)`: `mtc1 $zero` into a pair, `c.lt.d`/`neg.d` for the absolute value, `ldc1` of a
rodata double, `add.d`/`sub.d` rounding, a stack home for the integral part (`sdc1 $fv1, 0x0($sp)`, frame 8), a
`bc1fl` with `neg.d` in its slot, `iptr` in `$a2` (the double argument fills `$a0`/`$a1`'s slots). The function right
after it is the matched `modff` (f32) with the same shape in single precision. gcc-2.7.2-kmc `-G0 -mips3 -mgp32
-mfp32 -O2`, the function's own profile.

The source change, and the measured result before and after: the m2c draft (the saved best, 1345) had lost the
copy that the `bc1fl; neg.d $fv1,$fv1` slot depends on, so it negated an unset local, and it carried an `if (0) goto`
fence. The matched `modff`'s C, with `f32` written `f64`, `0.0f`/`1.0f` written `0.0`/`1.0`, and its rounding constant
`8388608.0f` (2^23) replaced by the value the target loads (`D_8001BB30` = 0x4330000000000000, 2^52), was exact at once:
fast_judge 0, the app's judge 0 (1345 -> 0). `(void)&t;` before the rounding, as in the twin, is what keeps `t` in its
stack home. The literals compile into the unit's own pool and link byte-identical with the target's rodata.

Failed experiments that would otherwise be repeated: `prove_chain.py --families all --children 40` on the m2c best
judged all 340 children and none was below 1345; no rewrite of that draft can supply the value m2c dropped.

What is controlled evidence and what is one function: one function. The general lesson (check a matched neighbour of
the other float width before working an m2c draft of a libm routine; read each float literal from the target's data)
is on the repair list as request 1797926662-6f17 (a twin search across float width in the app).
