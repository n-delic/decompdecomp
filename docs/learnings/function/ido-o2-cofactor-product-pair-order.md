---
title: IDO -O2 cofactor: the second product written d * c, the negated one last as b * -a
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 117-instruction leaf in an N64 puzzle game returns one cofactor of a 3x3 float matrix, picked by row and column. The
project's profile is `-O1`, where the saved best was 8225 (and was a wrong program: two arms read other elements). The
target's `beql` and its filled delay slots are `-O2 -mips2`. After the profile, two things decide it.

**Control flow.** `switch (row)` with a `switch (col)` in each case, every arm a `return`, no `break` after an inner
switch and no final `return`: a column out of range falls into the next row's switch, which is what the target's
`b` to the next row's tests shows.

**Operand order.** The target loads each arm's four elements in reading order. The textbook expression does not:

| source (all nine arms) | score |
|---|---|
| `return a * b - c * d;`, `return -a * b + c * d;` | 1850 |
| the products in two locals (`x = a * b; y = c * d; return x - y;`) | 1360 |
| each element in a local of its own | 355 (order right, every load in a register variable's `$f2`, `$f12`, ...) |
| `a * b - d * c`, negated arms unchanged | 1470 |
| `a * b - d * c`, negated arms `c * d + -a * b` | 205 |
| `a * b - d * c`, negated arms `d * c + b * -a` | 60 |
| `a * b - d * c`, negated arms `c * d + b * -a` | 0 |

So, measured here: a subtracted second product loads its factors in the reverse of their written order; in the sum, the
product with the negation is evaluated first though it is written last, and `b * -a` loads `a`, `b`, then negates.
(Hypothesis: uopt orders the operands by expression weight; its source is not available.) The temporaries rotate through
the whole function, so one arm's change renames registers in later arms. With the products joined from the searched
best's two locals (1340), the negated arms alone gave 1190, the `-` arms alone 275, and both 20.

decomp-repair rule `float_product_pair_return_order` writes all the arms in one child: 1850 -> 0 from the textbook
expressions, and 840 -> 20 -> 0 (`commute_factor`) from a searched best with two locals an arm. `prove_chain` with every
other family stopped at 1475 and 365 from the same starts (400 judged variants each).
