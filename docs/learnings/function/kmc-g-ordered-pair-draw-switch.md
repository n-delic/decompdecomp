---
title: Drawing two sides in depth order: a `switch` on `order[i]` with the calls written in each case (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 145-instruction draw function: two points are transformed, their depths compared, an `s32 order[2]` filled in either
order, and a `for (i = 0; i < 2; i++)` loop draws one of two sides. The target has `beqz` to case 0, `beq` to case 1,
a `j` past both, and one shared `jal matrixPushConcat; addiu $s1, $s1, 1` tail that case 0 jumps into with the node's
address in `$a0`. The function needs `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, like its matched neighbours.

The source: `switch (order[i]) { case 0: if (table[side0] > 0.0f) { push(nodeA); push(&combined); draw(..); pop(2); }
break; case 1: /* the same with side1 and nodeB */ }`. The compiler merges the two call sequences itself. Controlled
result: that rewrite of the whole function was byte-identical at the first compile (app's judge).

The saved best spelled it as an m2c `if`/`else if` chain whose first arm set a pointer and did `goto` into the second
arm, with a byte pointer walking the frame (`*(s32 *)(p + 0x160)`) beside the counter. Under `-g` it scored 690 (1240
under the function's old profile), and `prove_chain.py --families all` closed it with the library's
`else_if_equality_chain_switch` (690 -> 220) then `counter_companion` (220 -> 0): no new repair was needed, only the
profile. The library's children judged under the recorded closer profile are already on the repair list.
