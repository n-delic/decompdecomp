---
title: kmc char symbol record view reduces where array cast does not
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 43-instruction N64 initialiser filling a
4 x 3 table of words with -1 (the target steps a row pointer by 0xC and walks each row downward with a cursor), over a
symbol declared `extern char SYM[];`. gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g.

The source change, and the measured result before and after (scores, the judge used): m2c's two byte cursors written as
`((struct { s32 e[0xC / sizeof(s32)]; } *) &SYM)[i].e[j] = -1`, both counters and tests kept: exact (the app's judge,
from a saved best that scored 380 under -g and 80 after library `pointer_byte_step_all`). The retyped declaration
`extern s32 SYM[4][3];` with `SYM[i][j]` is exact too.

Failed experiments that would otherwise be repeated: `((s32 (*)[3]) SYM)[i][j]` on the `char` symbol scored 1395 (the
inner loop was not reversed); `*(s32 *)(SYM + i * 0xC + j * 4)` and `((s32 *)(SYM + i * 0xC))[j]` scored 485.

What is controlled evidence and what is one function: controlled comparisons on one function. The rule is
`nested_fill_cursor_rows` (decomp-repair #4579).
