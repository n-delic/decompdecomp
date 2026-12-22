---
title: KMC GCC's compare tree returning one flag is a four-case switch
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

A 23-instruction N64 character classifier: `andi` on the parameter, `beq` against the second-lowest value with an
`slti` in its delay slot, then two compares on each side, every path returning 1 or 0.

m2c reads it back as nested `if`s with a result local, a comma condition (`(v == B) || (x = 0, v == C)`) and a `goto`
(score 600). The source is a `switch` with four grouped `case` labels returning 1 and a `default` returning 0:
exact at once, with a `u8` parameter or an `s32` one masked with `& 0xFF`, and the case labels in either of two orders.
decomp-repair rule `case_tree_flag_return_switch` makes the rewrite from m2c's draft (600 -> 0).

Failed experiment: decomprepair's `arm_tail_into_else_if` then `early_return_tail_else` only reach 115 from that
draft, and `compare_tree_switch` and the other switch-recovery families make no child on it.

One function; the judge's scores are controlled.
