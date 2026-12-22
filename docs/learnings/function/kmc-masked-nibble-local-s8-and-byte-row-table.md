---
title: a u8 nibble local is s8, its partner s32, and a byte table read at row and column is a declared u8 T[][8] (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 88-instruction N64 actor updater (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project default) that splits a
word into two nibbles, `a = (w >> 8) & 0xF; b = w & 0xF;`, tests them and reads a byte table at row `a`, column `b`.
The target keeps `b` in `$s2` and a plain copy of it in `$s3` (`addu $s3, $s2, $zero`, then `addu $v1, $s3, $zero`
before each compare with 9), with no `andi ..., 0xFF` anywhere on the nibbles. The table read adds the base before the
column: `sll $v0, $s1, 3; lui $v1, %hi(T); addiu $v1, $v1, %lo(T); addu $v0, $v0, $v1; addu $v0, $v0, $a0; lbu $a1, 0($v0)`.

The saved best was the m2c draft (1550): both nibbles in `u8` locals (each use re-masked with `andi 0xFF`), `extern u8
T[];` read as `*(T + (a * 8))` and `*(u8 *)((a * 8) + T + b)`, and m2c's goto ladder.

The source change, and the measured result before and after (scores, the judge used):

Three declaration edits to the draft, its goto ladder left as it was (the app's judge through `fast_judge.py`, then
`compile_and_diff`):

| edit | alone | with the earlier ones |
|---|---|---|
| `u8 b` -> `s8 b` | 841 | 841 |
| `u8 a` -> `s32 a` | 2074 | 335 |
| `extern u8 T[][8];`, the reads `T[a][0]` and `T[a][b]` | 1225 | 0 |

`b` as `s16` is the same as `s8` (335 with `s32 a`); `u16`, `u32` and `s32` give 2049-2074. A structured rewrite modelled on
the matched neighbour that follows it (the same nibble split and first test, `s32 a; s8 b;`) was 335 too, and 0 with the
table declared; the submitted match is that rewrite.

Failed experiments that would otherwise be repeated:

From the 335 state, every body-only spelling with the extern left `u8 T[]` stays 335: `((u8 (*)[8]) T)[a][b]` (one read
or both) and `(&T[a * 8])[b]`. Only a declared array of rows keeps the base's `la` whole and adds the column last, the
same as [kmc-byte-row-table-declared-two-dimensional](kmc-byte-row-table-declared-two-dimensional.md) found with a
staged sum. The prototype of the flag callee as `u8` (the matched callee returns `u8`) and dropping the draft's
`do { } while (0)` fence changed nothing (1550 each).

What is controlled evidence and what is one function:

Controlled on one function: each row above differs from the previous in the one declaration named, judged by the app's
judge. Repairs: decomp-repair rule `masked_byte_local_signed` (#4266, the `s8` step, then the existing
`narrow_widening` gives `s32`); the declared row table from m2c's unstaged reads is repair request 1797928319-020e
(`staged_byte_table_row` proposes nothing on this spelling).
