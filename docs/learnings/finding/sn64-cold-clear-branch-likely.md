---
title: A cold flag assignment can recover an annulled MIPS branch
kind: finding
compiler: SN64 GCC 2.7.2 (as0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

An N64 countdown renderer initialized a local eligibility flag to one and cleared it when a pair of comparisons was false. The clear and the unchanged path both continued at the same mode check. The original compiled code used a `beql` whose annulled delay slot cleared the flag. Its target and the fallthrough were the same instruction after the slot.

With an adjacent conditional assignment in C, RTL expansion produced the bitwise OR of the two predicates, a conditional jump, and a separate assignment of zero. GCC's first Jump pass converted the assignment to a comparison result. CSE represented that result as an unsigned nonzero test and Combine folded the test into the OR that wrote the flag. Merely naming the comparison result and using a nearby label did not preserve the original branch.

Put the false-only assignment after the function's normal return in the C source, and jump back from its label to the shared mode check. Normal completion still returns, and the original false edge alone clears the flag. The emitted code put the clear in the annulled `beql` slot at the original address and shared the following mode read on both paths. The branch word and the delay-slot word were byte-identical. There was no cold block left in the linked candidate.

The isolated change moved the whole-function judge score from 2,275 to 2,400 because other instruction positions shifted. A manually combined candidate later preserved both exact words at a score of 2,175. Duplicating the mode read on both source paths or duplicating only its address calculation retained extra physical blocks and scored worse. This evidence covers one branch and its adjacent words in one compiler build.
