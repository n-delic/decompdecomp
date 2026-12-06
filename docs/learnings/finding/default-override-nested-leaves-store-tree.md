---
title: default override nested leaves store tree
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function looked like and the exact compiler and flags: a 19-instruction N64 leaf (a float compare chain on
register leftovers, then `gLinkedOnGround == 0`), gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The m2c draft was
`v = 1; if (c1) { v = 2; if (c2) { v = 1; } } G = v;`. Four register rows differed: the local sat in $v1 where the
target keeps the choice in $v0, the register the global's address load also uses.

The source change, and the measured result before and after (the app's judge): writing the choice as an if/else tree
that stores into the global in each of the three leaves (`if (c1) { if (c2) G = 1; else G = 2; } else G = 1;`), with the
local gone, took the function from 20 to 0 under `-g` (180 without `-g`, where the profile was wrong; a
`compiler_experiments` trial plus `suggest` set the profile). Before this, no family of the library produced the
shape: `prove_chain.py --families all` judged all 122 children of the draft and none beat 20. `override_store_split` is
single-level and `join_store_into_leaves` needs an if tree before the store. Now `default_override_nested_leaves`
proposes it directly (tested on the draft: 0).

Failed experiments that would otherwise be repeated: a ternary `v = G ? 2 : 1` into the local scored 560; the
if/else into the local with one store after the tree stayed at 20 (the local keeps its own register).

What is controlled evidence and what is one function: one function, the draft to 0 in one step; the rule is a
register-allocation fact (a local live across the tests gets its own register, a store in each leaf does not).
