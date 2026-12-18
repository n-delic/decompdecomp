---
title: IDO unsigned word table initialization and global read-back
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
families:
  - unsigned_word_table_init
  - unsigned_word_table_init_readback
date: 2026-12-18
---

## Function and compiler

`func_8022AF68` (72 instructions, `aero-fighters-assaul`), built with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
Initialises a 12-word memory-range table (`gMemBlockRanges` / `D_80275E80`) with N64 KSEG0
addresses (`0x800DA800`, `0x80100000`, ..., `0x80000400`), calls `func_80204530()` twice,
clears a 3-word array (`D_80275F70`), calls `func_8022B1F4()`, and writes `D_80275F84`
(`gHeapResetMark`) and `D_80275F7C` (`gHeapCurPtr`).

The saved best (score 265) used raw `*((s32 *)(((char *)(&D_80275E80)) + off))` stores with an
out-of-order `0x2C` store ahead of `0x1C`, an `(unsigned char)` narrowing cast around
`func_80204530() + 0x80000400`, and `extern volatile long D_80275F84;` with a shared
`long long temp_t7`.

## Source change and measured result (exact app judge)

1. Retype `D_80275E80` from raw `s32 *` byte-offset stores to a `u32` array (`extern u32 D_80275E80[12];`
   or `typedef struct { u32 start; u32 end; } Range; extern Range D_80275E80[10];`), inline the
   `func_80204530() + 0x80000400` temp into index 7, and restore the `0x2C` (`[11]`) constant store
   to ascending index order.
2. Replace `temp_t7 = func_80204530() + 0x80000440; D_80275F84 = temp_t7; D_80275F7C = temp_t7;`
   (with `volatile long D_80275F84`) by plain `extern s32 D_80275F84;` and a read-back:
   `D_80275F84 = func_80204530() + 0x80000440; D_80275F7C = D_80275F84;`.

Measured scores (`fast_judge.py` and `compile_and_diff`):
- Saved best (`best.c`): **265**
- Clean `s32 D_80275E80[12]` + temp (no read-back): **810**
- Clean `s32 D_80275E80[12]` + read-back: **365**
- `Range` with `s32` fields + read-back: **365**
- `Range` with `u32` fields + temp (no read-back): **480**
- `Range` with `u32` fields + `0x2C` before `0x1C`: **600**
- `best.c` + `u32` table only (`unsigned_word_table_init`): **45**
- `best.c` + `u32` table + read-back (`unsigned_word_table_init_readback`): **35** (-> **0** after inlining `__repair_operand = D_80000318`)
- Flat `u32 D_80275E80[12]` + read-back: **0**
- `Range` (`u32` fields) + read-back: **0** (confirmed byte-identical in the app)

Hypothesis (IDO source is unavailable): `0x80000400` has type `unsigned int` in ANSI C; storing it
into an `s32` array/cast causes IDO 7.1 `-O2` to place `0x80000400` in `$a1` and emit the `[11]`
store last, whereas storing into `u32` lets IDO CSE `0x80000400` into `$at` for both `addu $t1, $v0, $at`
and `sw $at, 0x2c($v1)` scheduled ahead of `sw $t1, 0x1c($v1)`. Reading `D_80275F84` back for
`D_80275F7C = D_80275F84` causes IDO to materialize `&D_80275F84` into `$v1` (`lui/addiu $v1; sw $t7, ($v1)`)
without `volatile`.

## Failed experiments

- Trying `-O1` (9021), `-O3` (810), `-mips1` (1075), `ido-7.1-ncc` (810), and `ido-5.3` (810) on the
  clean `s32` source did not change the `s32` vs `u32` mismatch.
- Keeping `D_80275E80` as `s32` while reordering `[11]` before `[7]` or making `D_80275F84` `volatile`
  or an array (`D_80275F84[1]`) scored 330–765.

## Scope

One function (`func_8022AF68`), with controlled ablations isolating each edit (`u32` vs `s32`,
store order, and global read-back vs shared temporary). Implemented as Rust-only repair families
`unsigned_word_table_init` and `unsigned_word_table_init_readback` in `RetroReversing/decomp-repair#3643`.
