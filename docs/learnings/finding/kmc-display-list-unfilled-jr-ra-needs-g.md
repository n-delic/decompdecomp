---
title: KMC 2.7.2 display-list builder with saved registers and an unfilled jr $ra slot is a -g function
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 96-instruction N64 display-list builder (ten RDP commands through a gfx cursor, `$s0`-`$s3` saved for the
repeated command words), whose project profile is `-O2` without `-g`. The target ends `addiu $sp; jr $ra; nop`.

The source change, and the measured result before and after (scores, the judge used):

m2c typed a word table as `M2C_UNK` and read `*(&SYM + (idx * 4))`, which scales the index twice
(`sll 4` where the target has `sll 2`): `SYM[idx]` over an `extern s32 SYM[]` took the app's judge 310 -> 160.
The library's `word_symbol_byte_offset` offers this step. The rows left were only the epilogue (ours filled the
`jr $ra` slot). Adding `-g` to the function's profile alone made them exact: 160 -> 0.

Failed experiments that would otherwise be repeated:

None. Judged under `-g`, the unfixed draft scores 150, so neither step is exact alone.

What is controlled evidence and what is one function:

One function. Under KMC 2.7.2, `-g` keeps reorg from moving the epilogue's `addiu $sp` into `jr $ra`'s slot;
try the `-g` profile first when that slot is the only difference.
