---
title: Stepped-cursor loops written as for loops over typed record arrays, exact under -g
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 133-instruction routine with three loops
over six slots (a NULL search, a model-loading loop with a `break`, a set-up loop), built with
`-G0 -mips3 -mgp32 -mfp32 -O2 -g` (`addu $s0, $zero, $zero` in a `beqz` slot, a `nop` after each call without one).
The draft was a goto scan and two `do`/`while` loops stepping a pointer cursor and several byte cursors.

The source change, and the measured result before and after (scores, the judge used): each loop as
`for (i = 0; i < 6; i++)` reading typed record arrays by `[i]` (0x6C and 0x14 byte records, a table that is a member at
+0x10 of the 0x14 record folded into it), with `break` in the search and loading loops. Saved best 1890, 1090 with `-g`;
the typed rewrite was 0 at the first compile (app judge).

Failed experiments that would otherwise be repeated: turning only the goto into a `for` did not move the score (1090 to
1150 by itself); indexing the loops while keeping byte-stride arithmetic stopped at 630 to 815; the library's repair
chain stopped at 455 from the draft.

What is controlled evidence and what is one function: one function.
