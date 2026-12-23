---
title: An unused float field load and two hoisted float constants in a loop are an identical-arm if chain
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
A 51-instruction N64 list drawer. Before its `do`/`while`, `lui $at` / `mtc1` put 0.75f and 0.5f in saved float
registers; in the loop a `lwc1 $f0, 0x30($s0)` loads a node field nothing reads, and there is no `c.lt.s` anywhere.

The source change, and the measured result before and after (scores, the judge used):
After the loop's first call, `value = *(f32 *)(node + 0x30);` and then
`if (value > 0.75f) { T } else if (value > 0.5f) { T } else { T }`, where `T` is the rest of the body: the draw call,
`matrixPop()` and the step to the next node. jump2 merges the arms and deletes the compares, while the load and the
hoisted constants stay. 1102 (plain loop, `-g`) to 0, the app's judge.

Failed experiments that would otherwise be repeated:
The plain loop under `-g` (1102) and `prove_chain --families all` from it (no better child of 178). A level variable
set in the arms (617) or a ternary chain in an argument (1102) lose the constants. Arms holding only the draw call
(50): every instruction is right but `$s1`/`$s2` are swapped, because the parameter needs the references that the
step in each arm gives it.

What is controlled evidence and what is one function:
One function. The arms are scaffolding for what was probably a level-of-detail choice. Related:
`finding/dead-float-extend-kept-by-nested-identical-arm-compares.md`. Queued as repair 1797987622-682e.
