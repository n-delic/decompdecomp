---
title: unfilled slots and a reordered switch: add -g, then fix the arm order
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: observation
date: 2026-12-22
---

An 87-instruction N64 function with a three-case `switch` (compare tree). The target had `beqz; nop` where ours
filled the slot, and ended `addiu $sp; jr $ra; nop`: the `-g` marks. Flags: `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

The source change: the cases written in the order their code sits in the target (0, 1, 2; the draft had 1, 0, 2).
Measured with the app's judge: saved best 1010, arm order alone 460, `-g` alone 1110, both 0.

`prove_chain.py --families all` under the flags plus `-g` reaches it from the saved best in one step
(`compare_tree_arm_order`), so no new repair is needed; only a lane that tries library families under `-g` finds it.

One function; not a controlled test.
