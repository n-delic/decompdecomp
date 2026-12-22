---
title: kmc -g - a global read into a local before a compound store through a pointer
kind: finding
compiler: gcc-2.7.2-kmc
evidence: controlled
date: 2026-12-22
---

A 95-instruction N64 propeller drawer, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target loads a global
pointer between the read and the store of `*p += step` (`lw $v1, 0($s0); lui $a0; lw $a0, %lo(G); addu; sw $v1,
0($s0); lw $a0, 0x10($a0)`), then reads through the loaded pointer.

The source change: `*p += v; n = *(T **)((s8 *)G + 0x10);` became `n = G; *p += v; n = *(T **)((s8 *)n + 0x10);`
(a matched sibling drawer in the same game is written this way). Scores from the judge: 595 under the function's own
flags, 135 with `-g` added and no source change, 0 with `-g` and this one edit.

Failed: the 445 library children of the 135 source (none improved). Without `-g` the edit was not tried as exact;
the 595 and 135 figures are the unedited source.

One function; the repair is decomp-repair's `global_pointer_load_before_compound_store` rule.
