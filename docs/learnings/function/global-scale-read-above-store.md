---
title: a float global scaled by a literal, read before the store it follows (KMC -O2 -g)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 58-instruction N64 function: clears three fields, clears a flag bit through a pointer, computes a float global times
0.5f and uses it for three vector components after a call. The target loads the global before the flag store and builds
0.5f after it; the draft's `x = G * 0.5f;` after the store builds the constant first. Saved compiler flags lacked `-g`;
the matched neighbours used it.

The source change, and the measured result before and after (scores, the judge used):

`x = G; p->flags &= ~8; x *= 0.5f;` with `-g` added: 0 (the app's judge). The m2c draft scored 660 as it was and 200
with `-g` alone. Rule `global_scale_read_above_store` in decomp-repair makes the edit.

Failed experiments that would otherwise be repeated:

Splitting the multiply without moving the read (`x = G; x *= 0.5f;` or `x = x * 0.5f;`): 200 under `-g`. The same source
without `-g`: 520.

What is controlled evidence and what is one function:

One function. The record view of the draft's raw offsets (`m2c_field_record_view`) is also exact under `-g` (520
without it), so there are two routes to this match.
