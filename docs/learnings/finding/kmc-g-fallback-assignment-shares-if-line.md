---
title: Under -g, a fallback assignment on the same line as the next if drops a nop after the float compare
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 70-instruction leaf-like routine that sets a float reciprocal with a large fallback:

    x = -1e20f;
    if (a >= 0.0f) {
        x = 1e20f;
    }

Every instruction matched except one extra `nop` between `c.le.s` and the `lui` that loads the first constant
(score 100, app judge). Writing `x = -1e20f; if (a >= 0.0f) {` on one line removed it (100 -> 0).

The function also returns its first parameter (the target ends `move $v0, $s0`; the m2c draft was `void`).

No new repair is needed: from the `void` draft, `prove_chain.py --families all` under the flags with `-g` reaches 0
by itself (`void_returned_local`, 310 -> 100, then `debug_statement_boundary`, 100 -> 0). Under the draft's own
`-O2` flags the same draft scores 1030, so the gap is only trying the library under `-g`. One function.
