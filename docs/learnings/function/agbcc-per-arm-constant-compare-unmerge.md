---
title: agbcc register of a shared compare's constant: write one condition per arm
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags: a 66-instruction Thumb range test of a GBA
game, old_agbcc `-mthumb-interwork -O2`. The m2c draft (score 15, three register rows) had two guarded arms that each
set one variable to a constant and shared one compare through a goto:
`if (G1) { v = K1; goto L; } goto M; ... if (G2) { v = K2; L: if (x < a + v) goto M; } else { M: S }`.
The target loads both constants into `r6`; the draft's `v` took `r0`.

The source change, and the measured result before and after (scores, the judge used): symptom "constant for a compare
in the wrong register, loaded separately in two arms before one shared `adds; cmp; bge`". Each arm written as
`if (x > a || x < a + K) { S }` with its own literal constant, so the constant is a reload and not a variable's
pseudo; cross-jumping merges the two tails after allocation. Also the offset temporary of a parameter
(`t = p + 0x5000`) written as `p += 0x5000`. App judge 0 (byte-identical). decomp-repair `goto_constant_arm_unmerge`
does both (its second child applies `param_in_place_update`).

Failed experiments that would otherwise be repeated: reusing the variable for the byte and halfword loads of the first
block (they use `r6` too, but as reload registers) stayed at 15. The unmerge alone scored 700 and the parameter
update alone 15. Separate `if (x > a) S; else if (x < a + K) S;` arms with the parameter update scored 80; keeping
the shared block behind a goto scored 1010. `prove_chain --families all --combine 10` before the family found nothing.

What is controlled evidence and what is one function: one function. The reload explanation comes from reading
old_agbcc's `-dg` dump (the loads in the first block are reload registers); that the per-arm constant is a reload is a
hypothesis consistent with it, not traced in the compiler source.
