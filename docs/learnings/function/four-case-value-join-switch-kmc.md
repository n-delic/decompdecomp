---
title: KMC GCC four-case switch setting a value, with the success return after the failure
kind: function
compiler: gcc-2.7.2-kmc
evidence: controlled
date: 2026-12-22
---

A 55-instruction N64 part-object initialiser, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` plus `-g`: it
allocates 8 bytes, picks a kind from a dense four-case switch whose default returns an error, stores the object, and
returns 0, or returns the error when the allocation fails.

Judged with the app's judge, under `-g`:

- m2c's draft (compare tree, `goto` to a value join, `if (p) { ...; return 0; } return 2;`): 320 (480 without `-g`).
- Tree written back as the `switch` only: 250.
- `if (p) { ... } else { return 2; } return 0;` on the draft only: 1215.
- Both: 0.

The target shows the second shape in its tail: the success path jumps over the failure's `j; li $v0, 2` to
`move $v0, $zero`. decomp-repair's `case_tree_value_join_return_default_switch` does the first step and
`success_return_past_else` the second.

Without `-g` the switch with the else form was not judged; 480 is only the draft's score.

This is one function.
