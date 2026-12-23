---
title: A BSD cvt(): post-decrement loop tests as --n != -1, a guarded loop's init in both arms, an unprototyped helper (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function looked like: a 502-instruction float-to-text converter in a game's C library, 4.3BSD vfprintf's
`cvt(number, prec, flags, signp, fmtch, startp, endp)`: a `switch` on the format character with jump-table cases `f`,
`e`/`E` and `g`/`G`, calling already matched `modf`, `round` and `exponent` helpers. Its pool constants are the BSD
literals (1.0, 10, .01, 10, 10, 10, .0001, 10, 10), one pool word each. Its saved best was m2c's draft, 14123.

The source change and measurements (app judge, then `fast_judge.py`):
- Written from the published `cvt()` with the helpers' matched names, `int fmtch`, `u8 *` buffers and `'0' + digit`
  for `tochar`: 5316 at the first compile.
- This build guards the integer-digit loop with `number >= 1` (the 1.0 constant before the loop): written as
  `if (number >= 1) { for (p = endp - 1; integer; ++expcnt) {..} } else { p = endp - 1; }`, so `addiu $s0, $s4, -1` is in
  each arm as the target has it; `p = endp - 1;` once above the `if` gives another register: 4081.
- `exponent()` declared unprototyped, as BSD does (`char *exponent();`): with `char` in the prototype the call narrows
  the format character (`sll $a2, $s6, 24; sra`), the target passes it as is: 3680.
- `for (; prec--; *t++ = '0');` (three padding loops) written `for (; --prec != -1; *t++ = '0');`: the target decrements
  first and compares with a -1 held in a register (`addiu $s2, $s2, -1; addiu $v0, $zero, -1; beql $s2, $v0` at the
  guard, `bne $s2, $v0` at the latch); `prec--` copies and tests the old value (`move $v0, $s2; beqz $v0`): 0.

All three steps are decomp-repair JSON rules (#4811): `guarded_for_init_both_arms`,
`narrow_parameter_prototype_unprototyped`, `postdec_loop_test_minus_one`. Each rule's child reproduces its step's score.

Failed experiments: `while (prec--)`, `prec-- > 0` (3680), `--prec >= 0` (1730), `for (; prec > 0; prec--)` (2730);
the guard as `for (p = endp - 1; number >= 1 && integer; ..)` (6967). The library's best first step from the BSD
source was `o0_step_spelling`'s `prec -= 1` for `prec--` in the `for` condition (3366): another program, queued as a
module bug (repair request 1797993874-15c8).

Controlled evidence: one function, every step measured alone on the state before it; the -1 comparison was the same at
all three loops. Writing library code from its published source first was the move that counted (14123 -> 5316 at once).
