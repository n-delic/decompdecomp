---
title: A settings block's bytes copied to scattered globals: one byte array gives the `-2($a3)` base register (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 137-instruction leaf that copies about twenty settings bytes (`D_X0`..`D_X15`, one block) into game-state globals,
several of them through a choice (`G = (flag != 0) ? 2 : setting;`, `G = (mode == 1) ? 3 : (s8) setting;`). KMC GCC
2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. The target addresses two of the bytes off one register,
`lui $a3, %hi(D_X0C); addiu $a3, $a3, %lo(D_X0C); lbu $v0, 0x0($a3)` and two branches later `lbu $v1, -0x2($a3)`,
while every other byte has its own `lui`/`lbu`. It also reloads the flag and the mode globals after one join and
not after an earlier one, and puts a choice's constant (`addiu $a1, $zero, 2`) in the delay slot of the branch on the
flag, in a register the flag's own `$a0` pushes up.

The source change, and the measured result before and after (scores, the judge used):

The app's judge throughout (fast_judge, then compile_and_diff).
- m2c's draft and the saved best (1750): `if`/`goto block_8` ladders, scalar `extern u8`s, the byte at -2 as
  `M2C_FIELD(&D_X0C, u8 *, -2)`.
- Each conditional store written as one expression, the first block's shared tail written out in both branches:
  `if (P) { if (T) G = (X == 1) ? 3 : (s8) S; else G = 1; } else G = (X == 1) ? 3 : (s8) S;` (1750 -> 1120).
- The flag choice as `if (flag == 0) b = S9; else b = 2;` (or `b = (flag == 0) ? S9 : 2;`) with the constant in
  the else arm: jump.c rewrites `if (c) x = a; else x = b;` into `x = b; if (c) x = a;` only when `b` is a register or a
  constant, so `b = 2` sits above the branch, live with the flag's register, which gives `b` the next one (`$a1`). m2c's
  preset form `b = 2; if (flag == 0) b = S9;` gave 505 with everything else exact.
- The bytes as one array: `extern u8 D_X0[];` and every byte read as `D_X0[k]` (exact with the whole block as one
  array, and with only the three neighbours `D_X9[0]`, `D_X9[1]`, `D_X9[3]` as one; 505 -> 0). An array element's
  constant address goes through `memory_address`'s `force_reg` (explow.c), a scalar `extern`'s does not (expr.c keeps
  `(mem (symbol_ref))` for a VAR_DECL); cse's `use_related_value` then writes the second address as `reg - 2`
  (cse.c). That survives only when the last cse pass to see both addresses is the one that relates them: cse2 folds
  `(plus reg -2)` back into the constant address when it knows `reg`.
- Exact source recorded by the app (0): the choices above, `a = 0; if (...) a = S11; G = a;` for one store, bytes 0xA
  and 0xC read as `D_XA[0]`/`D_XA[2]` with `D_X9` still a scalar, and a `do { } while (0)` from the second statement
  through the flag choice (505 without it). With `D_X9` in the same array the fence is not needed (0 without it). A
  `NOTE_INSN_LOOP_END` stops `cse_end_of_basic_block` in cse1 only (`! after_loop`), so the fence leaves the relation
  for cse2 to make; it is scaffolding, to use only when no array spelling exists.

Failed experiments that would otherwise be repeated:

- A pointer local `u8 *p = &D_X0C; ... *p; ... p[-2];` set right before its first use: cse knows `p`'s value on the
  path and folds `p[-2]` to the constant (905); set at the top of the function: the `la` lands in the entry block (600).
- `(&D_X0C)[-2]` with `D_X0C` a scalar: no register holds `D_X0C`, nothing to relate to (545).
- Both choices as `if (flag != 0) b = 2; else b = S9;` (constant in the then arm): not rewritten, `b` takes `$a0` (70).
- An array based at `D_XA` with `D_X9` left a scalar: cse1 relates, cse2 folds back (505).

What is controlled evidence and what is one function:

One function, verified by the judge. Each of the three edits (one-expression stores with the copied tail, the constant
in the else arm, the byte array) was undone alone from the exact source and measured (320, 505, 505). The
`force_reg`/`use_related_value` and LOOP_END readings come from GCC 2.7.2's own source and the `.cse`/`.cse2` dumps of
both spellings (`passes.py --save`). Repair requests: decomp-repair `goto_arm_statement_copy` writes the copied statement
into an out-of-scope variable here, and `neighbour_symbol_rebase` folds neither an `unsigned char` extern nor an
`M2C_FIELD(&X, u8 *, K)` read into a neighbour array.
