---
title: An m2c part drawer's three-kind if ladder is a switch once judged under -g (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
A 200-instruction part drawer: a matrix on the stack, a test of an `s16` kind (0, 1, 2) and a `j`/`beq`/`slti`
dispatch ahead of the arms. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, the profile its matched neighbours use
(the project default has no `-g`).

The source change, and the measured result before and after (scores, the judge used):
The m2c draft scored 2530 under the project default and 1370 under `-g` (app's judge). One step of the library's
`midpoint_compare_tree_three_case_switch` (`prove_chain.py --families all`) took it to 0. A typed rewrite with
`switch (kind) { case 0: ...; case 1: ...; case 2: ...; }`, the shared tail call written in both arms (no
`goto` into the other arm), was exact at its first compile.

Failed experiments that would otherwise be repeated:
None; do not tune the draft under the default profile first.

What is controlled evidence and what is one function:
One function. The repair family already exists; no new rule was needed.
