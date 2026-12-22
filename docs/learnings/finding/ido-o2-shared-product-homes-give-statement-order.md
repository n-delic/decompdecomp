---
title: IDO -O2, the frame homes of shared float products, read downwards, are the order of their statements
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 108-instruction N64 function that fills a rotation matrix from an axis and an angle (four squares, six doubled products,
nine stores). The project's profile was `-O1 -mips1`, where the saved best stood at 7384; `sdc1 $fs0` in the prologue and
doubles kept in `$fv0`, `$fa0`, `$ft4` across the whole body are `-O2 -mips2`.

**Symptom:** the target computes each product just above the store that first reads it (`mul.d; cvt.s.d; swc1 $ft0, 0x70($sp)`),
so m2c and every hand draft write it there. Then registers differ nearly everywhere: ours keeps the vector in `$f2`, `$f12`, `$f14`
and saves `$f20` to `$f26`, the target reloads the vector from the frame and saves only `$f20`.

**Rule:** uopt gives each local that holds a shared expression a frame temporary, numbered in statement order from the first
word under the declared locals downwards. ugen computes the value only where it is first needed. The code's order is therefore
the order of *use*; the homes give the order of the *statements*. Here the first `swc1` of each product went to

| home | 0x84 | 0x80 | 0x7C | 0x78 | 0x74 | 0x70 | 0x68 | 0x64 | 0x44 | 0x24 |
|---|---|---|---|---|---|---|---|---|---|---|
| value | yy | zz | xw | yw | yz | xz | ww | xx | xy | zw |

and the source is those ten assignments, in that order, in one block before the first store. The holes above 0x44 and 0x24 are
the temporaries of the doubles that got registers (three and a pad each). 0x6C is `ww - xx`, which no statement names: it is
shared by two stores.

**Measured (isolated judge, own profile once applied; the exact source confirmed by the app):**

| source | score |
|---|---|
| m2c draft: explicit `f64` temporaries, products beside their stores | 3162 |
| clean C, products as `f32` locals beside the stores that use them | 7311 |
| no product locals, `(f32) (2.0 * x * y)` at each use | 8427 |
| only the six doubled products moved above the first store | 5295 |
| only the four squares there | 8432 |
| all ten there, in reading order (`xx yy zz ww xy zw xz yw yz xw`) | 2544 |
| all ten there, in the order of the homes | 0 |

So count the homes before spelling anything: a home for every shared product, contiguous and not in the order the code computes
them, says "one block, this order".

**Did not help:** the vector or the products as local arrays (6061: a store through the pointer parameter makes IDO reload
them, which the target does not do after the first store), assignments inside the sums (`(ww = w * w) + (xx = x * x) - ...`, 8439), `-g3`
(7853 against 7311), the m2c draft with statements moved one at a time (`prove_chain` stops at 2192).
`((f64) x + (f64) x) * (f64) y` and `2.0 * x * y` compile the same.

decomp-repair: the rule `ido_quaternion_products_before_matrix` (its PR #4378) makes 7311 -> 0 in one child. From the reading-order
block, `parameter_read_scope` and the two `statement_slide` families reach 0 in five steps. The general form (sort by home, from
the m2c draft) is on the repair list, since a rule cannot sort by a captured number.

One function. The numbering is read from this function's frame and from the homes our own variants gave, not from uopt's source.
