---
title: a stored arm value and its call written in both arms (under -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 40-instruction node draw callback: a flag test, three colour globals set to 0xFF in each arm, a fourth set to a value
the arm picks, then one call. `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target sets up the call's `lw $a0` and
`addiu $a1`/`$a2` in each arm ahead of the `sw` instructions, then jumps to one shared `sw` and `jal`; the delay slot
after `jal` is a `nop`.

The source change, and the measured result before and after (scores, the judge used):

The arms each end with the store and the call (`G = v; draw(node->part, 15, 1);`), and jump2 cross-jumps them. The node
is read through a struct member (or `const`), so the loads may move ahead of the stores. An unused
`s32` array of 40 bytes keeps the 0x40 frame (-g keeps unused locals). App judge 0. From the m2c draft:
rule `arm_value_store_call_into_arms` (815, neutral alone), `const_read` 290, `walk_shape_chain` 0.

Failed experiments that would otherwise be repeated:

One call after the `if`/`else` (with or without the value local) leaves the argument setup after the join (320 to
1632). Without `-g` the delay slots are filled and no source is exact (the same C: 320).

What is controlled evidence and what is one function:

One function. The rule's chain was rerun with `prove_chain.py --combine 8` from the draft and reached 0.
