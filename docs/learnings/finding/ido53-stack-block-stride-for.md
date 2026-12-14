---
title: IDO 5.3 stack-copied block strided pointer loop to indexed for-loop and scalar local frame sizing
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-14
---

## What the function looked like

A 53-instruction N64 routine (`ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) copies a `0x138`-byte block from global data onto the stack (`sp2C = D_...;`) and then calls a helper on each `0x18`-byte record (13 iterations) in a strength-reduced pointer loop (`addiu $s0, $sp, 0x2c; addiu $s2, $sp, 0x164; ... addiu $s0, $s0, 0x18; bnel $s0, $s2`).

The saved best used a backward-`goto` pointer walk over `typedef struct { s32 w[0x138 / 4]; } Blk;` with three 4-byte scalar locals (`arg0` copied from `arg0_in`, `end`, and `var_s0`) declared before `Blk sp2C;`. Under `ido-5.3 -O2`, that matched every instruction except the frame size (`0x170` vs target `0x168`, score 2).

## The source change and measured result

Under IDO 5.3 `-O2`, each declared 4-byte scalar local above `Blk sp2C` reserves 4 bytes at the top of the frame (hypothesis, not read from IDO's source):

- 3 scalar locals (`arg0`, `end`, `var_s0`) + `0x138` block + `0x28` save area = `0x16C` -> rounded to `0x170`, placing `sp2C` at `0x170 - 0x0C - 0x138 = 0x2C` (score 2).
- 2 scalar locals (`end`, `var_s0`) + `0x138` block + `0x28` save area = `0x168`, placing `sp2C` at `0x168 - 0x08 - 0x138 = 0x28` (too low by 4 bytes).
- 1 scalar local (`s32 i;` declared before `Blk sp2C;`) + `0x138` block + `0x28` save area = `0x164` -> rounded to `0x168`, placing `sp2C` at `0x168 - 0x04 - 0x138 = 0x2C` (**score 0, byte-identical**).
- 1 scalar local (`s32 i;` declared *after* `Blk sp2C;`) gives frame `0x168` but places `sp2C` at `sp+0x30` and `end` at `sp+0x168` (score 3, 3 stack rows).

Rewriting `Blk` as `typedef struct { s32 w[6]; } BlkElem; typedef struct { BlkElem e[13]; } Blk;`, dropping `arg0_in`/`end`/`var_s0`, declaring `s32 i;` before `Blk sp2C;`, and writing `for (i = 0; i < 13; i++) { helper(..., &sp2C.e[i]); }` scored **0 (byte-identical)** in `fast_judge.py` and in the app's `suggest` recheck (from saved historical score 32 under `ido-7.1` / score 2 under `ido-5.3`).

Automated in `decomp-repair` family `stack_block_stride_for` (`RetroReversing/decomp-repair#3250`), which takes the saved best directly from score 2 to 0 on its first proposal.

## Failed experiments that would otherwise be repeated

- `for (var_s0 = sp2C.e; var_s0 < &sp2C.e[13]; var_s0++)` (pointer-walk `for` with `<`): score 875 (`sltu` + `addiu $s2, $sp, 0x2c` hoisted into prologue).
- `do { ... var_s0 += 0x18; } while (var_s0 != (u8 *)&sp2C + 0x138);` (inline end expression): score 1125 (hoists `&sp2C` into `$s2` and recomputes `$s2 + 0x138` inside the loop).
- Declaring `Blk sp2C;` before `s32 i;` (with either `sp2C = D_...;` or `Blk sp2C = D_...;`): score 3 (frame `0x168` is right, but `sp2C` lands at `sp+0x30` instead of `sp+0x2c`).
- Padding the `arg0_in` + `end` + `var_s0` form with `s32 pad` or `s32 pad[2]`: keeps frame at `0x170` or larger (score 5).

## Scope of evidence

Measured on one 53-instruction N64 function under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, with controlled comparisons of declaration order (`s32 i; Blk sp2C;` = 0 vs `Blk sp2C; s32 i;` = 3) and loop form (indexed `for` = 0 vs pointer `for` = 875 vs inline-end `do-while` = 1125) in `fast_judge.py`.
