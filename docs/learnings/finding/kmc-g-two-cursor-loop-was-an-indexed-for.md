---
title: KMC -g, a hoisted constant ahead of two cursor setups means an indexed for loop
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
a 58-instruction N64 name-to-text converter. m2c wrote its second loop as `if (n != 0) { d = dst; s = src; do { .. *s .. *d = ..; d += 1; s += 1; } while (d < n + dst); }`.
The target has the loop's constant (`li $a3, 0x20`) in the guard's delay slot, ahead of `move $a0, $s1; move $a1, $s2; addu $a2, $a2, $a0`.
Ours had the constant after the two moves.

The source change, and the measured result before and after (scores, the judge used):
`for (i = 0; i < n; i++) { d = &dst[i]; s = &src[i]; .. }`, or plain `dst[i]` and `src[i]`. The loop pass hoists the invariant first and makes the cursors after it.
App judge: 220 at the default flags, 60 with `-g` added, 0 with `-g` and the indexed loop (decomp-repair `guarded_two_cursor_copy_index_for`, pull request 4497).

Failed experiments that would otherwise be repeated:
A `for` over the source's own cursors (`for (; d < n + dst; d++, s++)`) after `d = dst; s = src;` scores 495.

What is controlled evidence and what is one function:
One function. The first loop (an early-return range scan) compiled the same in both forms.
