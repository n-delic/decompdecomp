---
title: An m2c pivot compare tree that only picks a stored value is a four-case switch (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2
evidence: verified
date: 2026-12-22
---

A 57-instruction N64 setup function: allocate, pick a per-kind step, store it, call a copy. Compiler
gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target tests `x == 2` first, then `sltiu x, 3`, with each arm's
constant loaded in a delay slot and one shared store.

The source change, and the measured result before and after (the app's judge): the saved best was m2c's nested
`if (x != 2) { g = x < 3; v = A; if (g) { if (x != 1) {} else goto lab; } else if ... } else { v = D; lab: store = v; }`,
730 (370 with `-g`). Written as `switch (x)` with cases 1 to 4 it was exact under `-g`; the order of the cases made no
difference, and neither did one store per arm against one shared store after the switch. Without `-g` the switch form
scores 360. decomp-repair rule `pivot_compare_tree_stored_value_switch` (#4618) writes it.

Failed experiments that would otherwise be repeated: `prove_chain.py --families all` with `-g` stopped at 55
(`statement_into_next_block`, `run_weight_scope`); no existing compare-tree or switch rule made a child on the draft.

What is controlled evidence and what is one function: one function.
