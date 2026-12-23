---
title: A table builder is exact from the m2c draft under -g, past prove_chain's default cap
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 95-instruction N64 function that builds interpolation-weight and angle tables (two counted loops, one with two
calls per pass), gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (its matched neighbours' flags). The m2c draft was
kept at `-O2` without `-g`.

Typed rewrite: `f32 T[][16]` subscripted in two `for` loops, double literals in place of the `extern f64` constants
and an `f32` angle advanced with `+=`. Without `-g` it scored 260 (the target has a `nop` before `mul.s` after each
call); with `-g` it was 1 (a data row) until the divisor was the source's short decimal `57.295779513`, not the full
precision of 180/pi; then 0. One byte of a literal pool word is enough to show which decimal was written.

From the draft, with `-g`, `prove_chain.py --families all --combine 8` reached 500 in three steps and stopped at the
400-variant cap; rerun on that child with `--max-judged 1100` it reached 0 (`double_literal_global`,
`debug_constant_initialization`, `statement_slide`). No new repair was needed. A stop at the cap is not a stall:
rerun on the best child first.

One function; the judge verdicts are exact, the general advice is one observation.
