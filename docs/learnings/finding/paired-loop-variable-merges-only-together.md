---
title: two loops' counter and previous-index merges pay off only together
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g (-G0 -mips3 -mgp32 -mfp32)
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: an N64 game, 72 instructions, two
back-to-back loops over four corners, each with a counter and a previous index (`for (i = 0, j = 3; i < 4; j = i, i++)`
written by m2c as `goto` loops with `var_s0`/`var_a1` and `var_s0_2`/`var_a1_2`). KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`, the flags of the matched neighbours. Without `-g` the draft scored 175, with it 15:
three register rows, the previous index in `$a2` where the target has `$a1`.

The source change, and the measured result before and after (scores, the judge used): standalone judge on the m2c
draft. Merging `var_a1_2` into `var_a1` alone 35 (the two counters then swap `$s0`/`$s1`), merging `var_s0_2` into
`var_s0` alone 15, both together 0. `prove_chain.py --families disjoint_local_merge --combine 10` reaches it; the
Deep Permuter's pair search composes only different families, so it does not (repair request 1797958217-90b5).

Failed experiments that would otherwise be repeated: removing the draft's `var_a1 * 8` temporary (30).

What is controlled evidence and what is one function: one function.
