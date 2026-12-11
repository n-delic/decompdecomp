---
title: A masked scalar row index recovers a deferred stack reload
kind: function
compiler: SN GCC 2.7.2 AS0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

An 877-instruction N64 renderer uses the same per-row byte displacement in multiple branches. The last five
register differences all came from one deferred stack read and its four uses in indexed symbol addresses. The
target loaded the displacement into `$t1`. The candidate assigned the low word of a private volatile carrier
to a new local immediately before the first address computation, and the compiler used `$a2`.

Define the scoped displacement scalar at its original computation before the intervening calls. Use the established
masked unsigned index in that definition, and let the four addresses consume the scalar directly. SN GCC spills it
to the original stack word and reloads it into `$t1`. The standalone load and all four address computations match.

The explicit late carrier scored 25 in the isolated linked ROM judge under AS0004. A scalar computed with a fresh
cast of the loop counter scored 110. A scalar computed from the existing masked index scored 0. With the rest of
the candidate fixed, both `index * 20` and the equivalent unsigned shift/add sequence scored 0. The existing Rust
`multiply_shift_add` family generated the latter, and recompiling both the normalized parent and emitted child
confirmed the equivalence.

The live judge initially recorded 6652 with AS0001. The final source scored 3900 there because of the assembler's
different floating-point encodings. The app's exact trial under AS0004 with the same flags recorded the match.
An independent linked replay after applying the profile scored 0 with all 877 instruction positions aligned.
