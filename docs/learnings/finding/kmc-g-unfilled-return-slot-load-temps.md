---
title: Unfilled jr $ra slot: -g plus loads written where they are read
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 40-instruction N64 2D vector
normalise returning its argument, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. The saved best differed only in the
epilogue (`jr $ra; addiu $sp` where the target has `addiu $sp; jr $ra; nop`), score 160. An unfilled slot there is
a sign of `-g`; a matched look-alike in the same file was already built with it.

The source change, and the measured result before and after (scores, the judge used): adding `-g` to the saved best
made it worse (200, a `nop` after each of the two `lwc1` whose value sits in a temporary). Writing those two loads
inside the sum that reads them (library `reload_temp_inline`) with `-g` was byte-identical (app judge).

Failed experiments that would otherwise be repeated: `-g3` alone (220); `-g` or `-g2` on the unchanged best (200).

What is controlled evidence and what is one function: both halves were judged on their own; one function.
