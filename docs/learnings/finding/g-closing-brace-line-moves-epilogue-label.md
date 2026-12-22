---
title: Under -g the closing brace's own line moves the epilogue label before a hazard nop (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 29-instruction N64 float leaf: a three-way lookup of a float pair by mode, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32
-O2 -g`. One row differed: a `j` to the epilogue aimed at the assembler's `nop` after the default case's `mtc1`, where
the target's aims past it.

The source change: the function's closing brace on the line of its last `return` (`return x; }`), 150 -> 0 (the app's
judge). cc1 writes a line note for the closing brace's own line before the epilogue, so the label and the `jr` are
separated by it. The rest of the match: `switch ((u32) mode)` (the tree `beq` 1, `beqz`, `beq` 2; a signed selector
gives `slti`), each case storing its own pair and returning, and the default returning through the pair's first local
(`x = 0.0f; return x;`), which gives the result and the pair their registers.

Did not help: `return 0.0f` in the default, or reordering the three float declarations (six orders, identical code).

One function; the line-note explanation is a hypothesis, not read in the compiler source. Repairs:
`debug_closing_brace_return_join` and `gcc_unsigned_ladder_goto_tail_switch` (decomp-repair #4703).
