---
title: "KMC GCC 2.7.2: a sound-record spawner's typed records, table elements for scalar externs and an s16 local"
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 245-instruction N64 racing game function that takes a sound record from a pool, fills it from a racer record, a
per-racer slot ring and a per-racer table, picks one of four animation frames in an if/else ladder (each arm stores a
flag constant and calls an unprototyped setter) and positions the record. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`.
The saved best (4890) was written with `char *` offset casts and separate `extern u16 D_...` scalars.

The source change, and the measured result before and after (scores, the judge used):

Scores are the app's judge (fast_judge.py), each step on top of the previous one:

- 4890 -> 2705: typed records for every `*(T *)(p + K)` (the sound record, a 0x2C8 racer record, a 0x8B4-stride table
  whose second symbol is a member at +0x15C), and the setter declared `void F();` as its matched sibling declares it.
  Unprototyped, a `u16` argument is passed as the target's `lhu` with no extension; with `void F(s16, s16)` it is `lh`
  (that edit alone on the old best: 4890 -> 4090).
- 2705 -> 1100: the four `extern u16 D_800F86xA` scalars are elements of a renamed table, `T[0x2D]` .. `T[0x5D]` (the
  index equals the flag constant each arm stores, and a matched sibling indexes the table by those flags). GCC 2.7.2's
  alias test lets a store to a struct member pass a load from a fixed scalar address but not from an array element, so
  with scalars the scheduler sinks `sw $v0, 0x10($s1)` below the argument's `lhu`, the arms' tails become identical and
  jump2 cross-jumps `sw; jal`; the target keeps the store first in each arm and a `j` to one `jal`.
- 1100 -> 715: the slot ring array starts 0x14 bytes below the first symbol the code names. The tell:
  `addiu $a0, $a0, -0x14; addu $a0, $a1, $a0; sb $v0, 0xD4($a0)` for a member at +0xC0 of the named symbol. Declared
  with a 0x14-byte leading pad at the lower address, the store comes out as the target's.
- 715 -> 215: two adjacent `s8` members tested `== 0` in one `&&` chain are merged by fold into one `lhu` and one test;
  nested `if`s keep `lb; bnez; lb; bnez`. (The library's compound_compare_constant_local reaches the same code with a
  constant local.)
- 215 -> 105: `if ((n = (s32) t + 1) >= 6)` with `u8 n`: the test reads the word value and the QImode local gets a copy
  (`addiu $v0, $v0, 1; addu $a0, $v0, $zero; andi $v0, $v0, 0xff`). assignment_at_use finds it.
- 105 -> 0: `s16 speed` for `speed = (s16) p->w >> 2;` compared with constants: the target shifts into a temporary and
  copies it into the local's saved register (`sra $a0, $a0, 18; addu $s4, $a0, $zero`). decomp-repair rule
  shifted_halfword_local_s16 (#4540) finds it.

The final source keeps plain `&&` early returns and `arg1 == 4 || arg1 == 5`: the `&`-of-comparisons and unsigned range
spellings give the same code.

Failed experiments that would otherwise be repeated:

- Respelling the speed value (`speed >>= 2` separately, a `(s32)(x << 16) >> 18` form) changes nothing; only the
  local's type does.
- `n = (s32) t + 1; if (n >= 6)` with `u8 n` is 110 (with `s16 speed`); only the assignment inside the test is exact.

What is controlled evidence and what is one function:

The step scores are one function, each judged by the app's judge, and the final source is recorded as matched by the
app. The alias ordering (struct member store vs scalar fixed-address load) and the `&&` byte-test merge are GCC 2.7.2
behaviours seen here once, not tested on a controlled snippet.
