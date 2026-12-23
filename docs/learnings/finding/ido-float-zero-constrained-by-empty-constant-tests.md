---
title: IDO leaf - the float zero is coloured last unless 12 ranges interfere with it; empty tests of a negation against distinct constants add them with no instruction
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-23
families: [ido_float_abs_arm_constant_tests]
---

What the function (or case) looked like and the exact compiler and flags:

An 80-instruction N64 leaf, an atan2 approximation (the flags above): float absolute values written
`if (x > 0.0f) { y = x; } else { y = -x; }`, a swap so the larger comes first, the ratio and the difference stored to
two `volatile` frame words, `ratio * K1 + K2 * diff * ratio`, then sign fixes. The target keeps the float zero it
compares with from the first instruction to the last in `$f2` (`mtc1 $zero, $f2`). A source with every instruction
and stack slot right (155) had a 31-row three-way cycle: zero in `$f18`, the larger value in `$f2`, the ratio in
`$f16` (target: zero `$f2`, `$f16`, `$f18`).

The rule (read from uopt's own listing, the `ido-7.1-listing` build with `-Wo,-zdbug:5 -Wo,-l,regs.L`; each range
prints `:::interfere with:::` and its `forbidden` registers):

- In a leaf, ranges with fewer interfering ranges than float registers (12: `$f0 $f2 $f12-$f18`, `$f20-$f30`) are
  unconstrained and coloured in bit order, and every constant's bit comes after every variable's and operation's
  (the `{0|0}` 0.0 entry was bit 90 of 96 here). So a constant live through the whole function is coloured last,
  in whatever register the variables left (`ido-uopt-register-priority-and-order.md` has the leaf order).
- A range with 12 or more neighbours is constrained and coloured first, by priority. The zero then took `$f2`
  (`$f0` is in its `forbidden` list), and the variables after it fell into the target's `$f16`/`$f18`.
- `if (e) {}` and `if (e == K) {}` emit nothing, but at colouring time they are uses: the tested expression
  becomes a range across the new block (as in `ido-empty-if-on-float-product-colours-it.md`), and each *distinct*
  constant tested is a range of its own, live beside the zero. `if (e) {}` compares with a 0.0 entry of its own
  (`{986|0}`), not the zero the function uses; `if (e != 0.0f) {}` uses the function's zero and adds nothing.
- Neighbours of the zero: 10 with the plain source, 12 with `if (-x) {} if (-x == 1.0f) {} if (-x == 2.0f) {}` in
  both else arms (the two negations, the test's 0.0 and 1.0 and 2.0 are new; listing checked).
- A tested *product* or sum becomes a uopt range in `$f0`/`$f2`/`$f16`.. instead of ugen's `$f4`-`$f10`, which is
  visible; a negation copied straight into a coloured variable is not (as1 drops the copy). Put the tests where the
  value goes straight into a variable.

The source change, and the measured result before and after (scores, the judge used):

```c
} else {
    if (-arg1) {}
    if (-arg1 == 1.0f) {}
    if (-arg1 == 2.0f) {}
    var_fv0 = -arg1;
}
```

in both abs arms: **155 -> 0** (fast_judge, then the app's `compile_and_diff`: byte-identical, recorded as matched).
The submitted form used `n0 = -arg0; if (n0) {} if (n0 == 3.0f) {} var_ft4_2 = n0;` and `n1 = -arg1; if (n1 == 1.0f)
{} var_fv0 = n1;` (also 0). The frame's five words above the two `volatile` slots are plain unused `f32` locals (an
unused local keeps its frame word at `-O2`), not `volatile` pads. decomp-repair rule `ido_float_abs_arm_constant_tests`
(RetroReversing/decomp-repair#4805) makes the edit from the 155 shape: its `all` child judged 0, each one-arm child
155, no child on the matched C.

Failed experiments that would otherwise be repeated:

- From earlier sessions: a named zero local in 128 spellings (copy propagation folds it back to the constant),
  empty-if reads in 625 variants, removing `volatile` (3065: the zero is then rematerialised), a `goto done` result
  variable (255), ido-5.3 / -O3 / -g3 / ncc profiles (155 or worse).
- Tested products `t2 = sp8 * K2; if (t2) {} t3 = t2 * ratio; if (t3) {}` made the zero constrained (116) but put
  the products in uopt registers and computed them before `ratio * K1`; a tested `ratio * K1` alone: 190; several
  tested products: 967-1822 (spills, the frame grows).
- Tests on the sign-fix arms' results (`a = K - v; if (a) {} v = a;`): 285 to 2017; they extend the test constant's
  own range until it is constrained too and takes `$f0`.
- Only 1.0f/2.0f tests (no plain `if (-x) {}`), `!= 0.0f` tests, or one arm only: 155 (11 neighbours).
- Replacing the two `volatile` words by a local array or address-taken locals: 3835-3905 (promoted to registers).

What is controlled evidence and what is one function:

Controlled on one function: the listing shows the zero's interference list grow from 10 to 12 with the tests and
its colouring move from last (unconstrained) to first (constrained, `$f2`); one fewer distinct constant leaves it at
11 and the score at 155. That constants always follow variables in a leaf's bit order is seen in this function's
listings and the cited finding's, not read from uopt's source.
