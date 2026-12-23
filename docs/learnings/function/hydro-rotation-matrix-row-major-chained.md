---
title: Rotation matrix stored with its transpose: statements in row-major order, not in store order
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 116-instruction leaf that builds a 3x3 rotation from three angles (`lwc1` table lookups, `mul.s`, `nop` before
`mul.s` under `-g`) and stores it with its transpose in a second 3x3, plus zero positions, two 1.0 scales and a type.

Exact: named `f32` locals for the sine and cosine values (as in the matched sibling without the transpose), then the
nine elements in row-major order, each as one chained statement `mat.m[i][j] = inv.m[j][i] = expr;`.

The target's `swc1` order (m21, m01, m11, m20, m22, m00, m02, m10, m12) is the scheduler's, not the source's: a draft
that writes the statements in that order, with the same expressions, scores 1260 (44 differing rows).

Failed: `prove_chain.py --families all --combine 8` (1065); a climb over statement order, temporaries and operand
order from the store-order draft (390). One function.
