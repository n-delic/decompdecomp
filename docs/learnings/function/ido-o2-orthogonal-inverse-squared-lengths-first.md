---
title: IDO -O2 orthogonal matrix inverse: field reads, not m2c's temporaries, and the three squared lengths before the divisions
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 128-instruction leaf in an N64 puzzle game inverts a scaled orthogonal 4x4 float matrix: each row's squared length, its
reciprocal (`div.d`, `cvt.s.d`), the transposed 3x3 scaled, the translation row as three negated dot products, then
`0, 0, 0, 1`. The project's own profile is `-O1 -mips1`, where the saved best was 11791.

**Profile.** The frame saves `$f20` with `sdc1`, values stay in `$f0`, `$f2`, `$f12`..`$f18` across statements, loads are spilled
to unnamed slots and `mul.s` follows its `lwc1` with no `nop`: `-O2 -mips2`. The app's notes named `-O2 -mips3 -32` because
the saved best scored lower there (6687, against 10180 under `-mips2`). A score of the wrong C does not choose the profile; the
target's instructions do.

**Source.** Written from the arithmetic, not from the draft:

```c
a = m->m00 * m->m00 + m->m01 * m->m01 + m->m02 * m->m02;
b = /* row 1 */; c = /* row 2 */;
a = 1.0 / a;
b = 1.0 / b;
c = 1.0 / c;
o->m00 = m->m00 * a;  /* ... nine of them */
o->m30 = -o->m00 * m->m30 - o->m10 * m->m31 - o->m20 * m->m32;  /* ... three */
o->m03 = 0.0f;
o->m13 = 0.0f;
o->m23 = 0.0f;
o->m33 = 1.0f;
```

The frame says how many locals there are: the four spill slots are `0x14..0x20($sp)` in a 0x30 frame, so three words of
declared locals sit above them. `0x14` is used for two different fields, which a named local would not explain.

| source, all under the profile above | score |
|---|---|
| the shape above | 0 |
| `o->m03 = o->m13 = o->m23 = 0.0f;` (one more slot) | 10 |
| the chain, and a fourth unused `f32` | 2 |
| `m[i][j]` on `f32 (*)[4]`, the chain | 1701 |
| the same, and a fourth `f32` | 1558 |
| each reciprocal written with its sum inside (`1.0 / (sum)`), the chain, a fourth `f32` | 9817 |

From m2c's draft (15886) four edits reach 0. The first alone is worse, and together with the second it is most of the way:

| edits, added in this order | score |
|---|---|
| temporaries read as fields | 15971 |
| three sums first, one `f32` each, then `r = 1.0 / r` | 2071 |
| the last translation store above the constant stores | 1556 |
| named members | 0 |

**Repairs.** decomp-repair rule `row_reciprocals_from_field_sums` (#4445) does the first two in one child; `inferred_record_layout`
(900) and `late_load_store_hoist` (0) finish. Without the rule `prove_chain --families all` stopped at 5152 after 400 variants.
The profile lead is on the repair list as an app change.

Failed: keeping m2c's order with each sum split from its division (5776 to 7587; with the first store below the divisions
and named members too, 1970): IDO does not regroup them.
One function's evidence.
