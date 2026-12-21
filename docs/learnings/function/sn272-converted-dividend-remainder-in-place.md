---
title: two remainders of converted floats in a row, the first taken in the variable that holds its dividend
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function looked like: a 266-instruction N64 statistics printer (30 `sprintf` calls) that starts by turning two
`f32` timers into minutes and seconds. The saved best was 105 after 54 attempts: 21 rows, all registers. The target
converts the second dividend straight into the saved register that ends up holding its remainder (`trunc.w.s $f2, $f0;
mfc1 $s0, $f2; mult $s0, $a3; ...; subu $s0, $s0, $v0`); ours converted it into `$a2` and gave `$s0` to the quotient.

The source change, and the measured result before and after (app judge, the function's own profile, no profile change):

- `m = (s32) (t * K) % 60;` written `m = (s32) (t * K); m %= 60;`, with `s = (s32) u % 60;` left as it is: 105 -> 0.
  `m = m % 60;` is the same, and `m %= 60;` may also stand after the statement for `s`. The conversion for `m` has to
  come before that statement: the same edit with `s` computed first scores 330.
- The other remainder alone in place: 2525. Both in place: 2450.
- decomp-repair family `dividend_in_place`, extended to a converted dividend (decomp-repair #3823). Before that it read only a sum in
  parentheses (`x = (a - b) % 5;`), and refused a cast in front of it and any float inside.

How to read it in a target: the register `mfc1` writes. The same register as the final `subu`'s result is a remainder
in place (`x = (s32) f; x %= K;`); a scratch register (`mfc1 $a2` ... `subu $s1, $a2, $v0`) is the one-line form. Read
it for each remainder on its own: this function has one of each.

Failed experiments that would otherwise be repeated, from earlier agents' notes: another declaration order (no change),
the `1/3600` constant held in a local (455 -> 450), the second remainder computed first (1860). The match scores 0 with
or without the saved best's `do { } while (0)` fences.
The function also needed its profile moved to the 0006 build first (4640 -> 455, done earlier by the app).

What is controlled evidence and what is one function: one function. That the variable's second assignment is what gives
the dividend the saved register is a hypothesis; the allocation dump of the match was not compared.
