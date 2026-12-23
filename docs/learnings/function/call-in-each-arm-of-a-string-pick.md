---
title: a call written in each arm of a string pick gives the target's literal order and register
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-23
---

A 189-instruction loading screen of an N64 racing game picks a picture name through an if/else ladder and loads it,
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target loads each literal into `$a0` and jumps to one `jal`.

The source writes the call in every arm (`result = load("A");`), the last two as `if (c) { load("HA") } else
{ load("ME") }`. Held in a `name` variable and called once after the ladder, the best is 95: the last default is set
before the compare's constant and the mask sits in `$a1` instead of `$a0`. m2c's `name = "ME"; if (c) name = "HA";`
also puts the two literals in .rodata the wrong way round (literals are emitted in source order).

Measured: from the partly repaired draft 515 -> 95 (decomp-repair rule `string_default_into_else`, #5106) -> 0
(`join_store_into_leaves`). `default_into_else` made no child while the values were string literals, and did once
they were symbols. A ternary chain as the call's argument scored 3090; `switch` and externs for the two names stayed
at 95.

One function; not tested on another compiler.
