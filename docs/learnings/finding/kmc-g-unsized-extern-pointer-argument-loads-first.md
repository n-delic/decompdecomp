---
title: under KMC -g a pointer argument read from an unsized extern array loads before the float constants
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A guarded call `draw(G, 121.0f, 90.0f, 32000.0f, 0, 1.0f);` whose target block starts `lui $a0; lw $a0` and only then
builds the float arguments, while ours builds the constants first and loads `$a0` last (290 with `-g`, three such
blocks, 17 differing rows).

Declare the pointer global as `extern s32 *G[];` and pass `G[0]`: 290 -> 190 (some of the symbols) -> 0 (all three).
`prove_chain.py --flags '... -O2 -g' --families unsized_extern_array` reaches it in two steps. The first call of the
function, where the load already came first, keeps its scalar extern.

Without `-g` the saved draft scored 1250, so the family only shows its effect once the profile is right.

One function (103 instructions); the reason the unsized array changes the order is not confirmed in the compiler
source.
