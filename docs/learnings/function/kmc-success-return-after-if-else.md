---
title: a success return written once after an if/else whose else returns the failure value (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 70-instruction N64 object initialiser: allocate, find the largest of a halfword column, set two callbacks. The target
ends `sw $v1,0($s0); j L1` (the success path), `j L2; li $v0,2` (the failure), `L1: move $v0,$zero`, `L2:` the epilogue.

The source change: `if (c) { ...; return 0; } return 2;` became `if (c) { ... } else { return 2; } return 0;`. With
`-g` added to the profile, that one edit took the saved best from 170 to 0 (app judge, recorded matched). Under the
function's flags without `-g` the matched source scores 160 and the saved best 330. `-g` alone on the saved best: 170.

The rewrite is decomp-repair's `success_return_past_else` rule. `prove_chain --families all` found nothing before it
(stopped after 250 of 902 children, and the unjudged ones were not checked).

Failed: an early `if (c == NULL) { return 2; }` guard (745).

One function; not a controlled study.
