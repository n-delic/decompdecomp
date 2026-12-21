---
title: A halfword row-table read added to a global is one compound add of a row array element (IDO 5.3 -O1)
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:
An N64 lap-advance function of 223 instructions, built with ido-5.3 `-g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul -woff 649,838,712`. It adds a halfword from a table of 16-halfword rows to a global timer:
m2c writes `G = G + (*(s16 *) (T + ((k << 5) + (i * 2))));`.

The source change, and the measured result before and after (scores, the judge used):
`G += ((s16 (*)[16]) T)[k][i];` (isolated judge, fast_judge): 1280 -> 0, the match the app recorded.
The rest of the source was the o1-lift greedy's best. The decomp-repair rule `row_table_compound_add`
(RetroReversing/decomp-repair#4012) now writes it.

Failed experiments that would otherwise be repeated:
- Each half alone does nothing: the row subscript with `G = G + ...` stays 1280, and `+=` over the byte sum is 1300.
  Only the two together give the target's temporaries.
- Folding the step into the subscript (`[++i]`) scores 1345 with the byte sum, and 2395 or 2472 with the row array.
  `i++;` on the same line scores 920.

What is controlled evidence and what is one function:
This is one function; no controlled test.
