---
title: A KMC GCC 2.7.2 early-return compare tree is a three-case switch with a default
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 208-instruction N64 menu handler (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile). After
a confirm-button test it dispatches on the selected item: `lw $v1, sel; li $s0, 1; beq $v1, $s0, case1; slti $v0, $v1,
2; beql $v0, $zero, L; li $v0, 2; beqz $v1, case0; j default; L: beq $v1, $v0, case2; j default`. The three case bodies
follow in order 0, 1, 2; every case returns, and the default (`setMenuItemHighlight(sel, 1)`) is cross-jumped into the
identical call at the end of the function. m2c, and 41 attempts after it (saved best 1830), had the tree as
`t = 1; if (sel != t) { if (sel >= 2) { if (sel != 2) { D } case2 return; } if (sel != 0) { D } case0 return; } case1`.
A matched sibling handler (two cases) was written as a `switch`, which was the hint.

The source change, and the measured result before and after (scores, the judge used):

The tree written back as `switch (sel) { case 0: ... return; case 1: ... return; case 2: ... return; default: D;
return; }`, bodies in source order, with case 1's `t = 1; if (playerCount == t)` written as `playerCount == 1`:
1830 -> 0 in one edit (app judge, `fast_judge.py` and `compile_and_diff`). With the bodies copied verbatim (the
`t = 1` copy kept) it is 210; decomp-repair `arm_private_rename` takes that to 0.

decomp-repair rule `return_tree_default_switch` (#4293) writes the switch from m2c's tree (both `t = A; if (v != t)`
and `if (v != A)`): its child is 110 from the saved best, and `prove_chain.py --families all` reaches 0 with
`arm_private_rename` from there.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` on the saved best: no child of the first 400 of 1400 improved, and none of them
  writes a `switch`.
- No existing family wrote it, as of decomp-repair b995533a: `embedded_if_tree_switch`, `early_return_tree_switch`,
  `compare_tree_switch_repairs`, `compare_tree_default_switch`, `if_tree_switch_repairs`, `statement_tree_switch`,
  `nested_test_switch`, and every one of 150 switch/tree/ladder/dispatch/case modules and 583 rules, also with the
  compare written as a literal.

What is controlled evidence and what is one function:

One function. The dispatch shape (`beq A; slti B; beql; beqz; j default`) is GCC 2.7.2's for a small switch with a
default; that the bodies follow in source order is the case here, not a controlled test.
