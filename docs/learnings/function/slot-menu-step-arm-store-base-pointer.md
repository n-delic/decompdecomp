---
title: slot menu step arm store base pointer
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 186-instruction menu step in an N64 racing game (SN GCC 2.7.2, `-G0 -mips3 -O1`, the function's own profile; no
profile change). Twice: resolve the selected slot's state through a call and dispatch on it (cases 4, 1-2, 5, as a
`slti`/`beq` tree), and between the two halves advance a `u8` index by `(i + 5) % 4` or `(i + 3) % 4` depending on a
flag byte 11 bytes past the index. The target reads the flag as `lbu $v0, 0xb($a1)` with `$a1 = &index`, and the
else arm reloads the index with its own `lui; lbu %lo(index)`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge), confirmed by `compile_and_diff` (0, byte-identical).
- Saved best (m2c gotos, flat `extern s32` byte tables, `volatile` return, inline helpers): 835.
- Rewritten as one `SlotRec` record array (`cap`, `cnt`, `prev`, `state`, stride 0x134) and two real `switch`es
  (`case 4`, `case 1: case 2:`, `case 5`; four case values with the range give the compare tree, no jump table):
  2320, every row outside the index step matching.
- `join_tail_arm_split` (library) split the shared `(i + n) % 4` store into the arms: 1055; no family moved it.
- A block `{ u8 *p = index; if (index[0xB] != 0) { p[0] = (index[0] + 5) % 4; } else { p[0] = (index[0] + 3) % 4; } }`:
  0. Reading the index through `p` in the then arm also gives 0; reading it through `p` in both arms gives 250.
  New family `arm_store_base_pointer` (decomp-repair) emits these three children.
- Equivalent: `u8 *q = p + 0xB; if (*q)` with `p` used in both arms: 0 (the match submitted).

Failed experiments that would otherwise be repeated:

- `if (p[0xB])`, `if (*(p + 0xB))`, `p` assigned on its own line: 250 each; cse folds `p + 11` into the symbol
  `index+0xb` and loads it with its own `lui` pair.
- `extern u8 index;` (scalar) with `&index` everywhere: 3231 (the call and switch halves lose the `$s0` base).
- One `n = flag ? 5 : 3; i = (i + n) % 4;` statement: 2320 (`sra`/`sll` instead of the target's `andi 0x1fc` per
  arm).

What is controlled evidence and what is one function:

One function. The hypothesis that a register-held base for the arms' stores lets cse address the condition's
constant element through it is not checked in cse.c.
