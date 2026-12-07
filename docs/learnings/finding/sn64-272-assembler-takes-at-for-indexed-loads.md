---
title: SN64 GCC 2.7.2 takes $at for an indexed global load; KMC takes the destination
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 411-instruction N64 HUD display-list builder (a texture choice by a switch, then a 7x5 tile loop of
LoadTile/SetTileSize/TextureRectangle commands). Its range's profile was KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O1 -g`;
the compiler map named SN64 GCC 2.7.2 (0001) `-G0 -mips3 -O1 -mgas -meb -mhard-float`.

The source change, and the measured result before and after (scores, the judge used):

The saved best (m2c scaffolding, 92 attempts by 11 agents) was 1520. A plain rewrite from the target (gRawWords on
`gfxCursor[0]++`, two `do`/`while` loops over u32 counters, s16 parameters) was 925 under KMC; `s32` locals for the
table byte and the mode halfword, the mode test as `if (mode < 0x15) { if (mode >= 0x11) goto ready; }`, and the third
parameter taken as `s32` and narrowed at `ready:` (`oy = arg2;`, so its copy lands in that block) took it to 15. The last
15 was `lui $at; addu $at,$at,$v0; lbu $a1,%lo(hudEntryKeys)($at)` versus KMC's
`lui $a1; addu $a1,$a1,$v0; lbu $a1,%lo(hudEntryKeys)($a1)`. The RTL is the same in both (greg:
`(mem (plus v0 (symbol_ref hudEntryKeys)))`): GCC prints `lbu $a1,hudEntryKeys($v0)` and the assembler picks the
temporary. The same C under SN64 2.7.2 (0001) `-O1` is byte-exact (fast_judge 0, compiler_experiments EXACT, applied with
suggest).

Controlled probe (`int s_index(int i, int j) { return q_bytes[i] + q_words[j]; }`): KMC 2.7.2 at -O1 and -O2 and
gcc-2.8.1-pm use the loaded register as the temporary; SN64 2.7.2 (0001) uses `$at`; SN64 2.8.1 -O2 builds the address
with `addiu` and shows neither. `compiler_fingerprints` now reads this as the habit "indexed loads through $at".

Failed experiments that would otherwise be repeated:

Under KMC no C spelling moves the temporary to `$at` except loading into the index's own register
(`key = byte; key = table[key];`), which then puts the index in the wrong register (10). `char` vs `u8` table, pointer
arithmetic, `i[table]`, u8/u16/u32/s16 index temporaries: all 15 or worse.

What is controlled evidence and what is one function:

The assembler habit is controlled (the probe). The source shape (goto out of the mode test, narrowing at the label)
is one function.
