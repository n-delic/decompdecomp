---
title: A float product plus a dot sum written as `v = x; v += y;`, and one scale local reused (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 224-instruction rigid-body impulse function: `denom = mass * (n.n) + (r.n);` then a clamp and `speed / denom`.
With everything else right, the one expression scored 325 (two `nop`s missing before `mul.s`, the denominator and the
squares one float register off). Writing

    denom = hull->invMass * (normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2]);
    denom += rotTerm[0] * normal[0] + rotTerm[1] * normal[1] + rotTerm[2] * normal[2];

is exact (0, the app's judge). Named locals for one of the two sums were not (125 to 1060).

Before that, two float locals with disjoint lives (`impulse * invMass`, later `impulse * -2.0f`) had to be one variable:
570 -> 325 (the library's `float_local_merge`). The clamp is `if ((d >= 0.0f ? d : -d) <= eps)`, which gives `bc1fl` with
`neg.s` in its slot. The split is now the library rule `float_sum_stepped_in_place`; m2c's `M2C_FIELD(p, f32 **, k) + 0xC`
(a byte offset scaled by four) is `m2c_field_wide_pointer_byte_add`.
