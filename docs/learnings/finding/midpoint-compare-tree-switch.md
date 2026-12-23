---
title: A compare tree pivoted on the middle case is a three-case switch (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-23
---

An N64 game's 28-instruction seek function, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`: the target tests
`beq v, 1`, then `slti v, 2` and `beqz v`, else `beq v, 2`, with the arms in the order 0, 1, 2. m2c writes it as
`if (v != 1) { if (v < 2) { if (v == 0) {..} } else if (v == 2) {..} } else {..}`.

Writing `switch (v) { case 0: ..; break; case 1: ..; break; case 2: for (;;) {} }` scored 0 on the first compile
(600 without -g; the saved if ladder 1440 with -g). decomp-repair rule `midpoint_compare_tree_three_case_switch`
(#4822) makes the rewrite.

`compare_tree_switch_repairs` and the other switch families gave no child. One function.
