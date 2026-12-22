---
title: IDO, adjacent words cleared from registers holding 0 are u64 members, and an attempt at 480 under -mips1 was exact under -mips2
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 67-instruction N64 record initialiser (allocate, clear two pairs of 0x18-byte slots in a
loop, store three byte parameters, link the record at a list's tail), set to `ido-5.3 -O1 -mips1`. In the loop the target
has eight `addiu $tN, $zero, 0x0` and stores those registers in pairs, the low word first (`sw $t9, -0x4($v1); sw $t8,
-0x8($v1)`), while its halfword clears use `$zero`. IDO's 32-bit code builds a 64-bit zero in a register pair; a 32-bit
zero is stored from `$zero`. So each pair is one `u64` member.

The target uses loaded values at once (`lbu $t8; sb $t8`, `lw $t9; bnez $t9`) with no `nop`: `-mips2` code
(finding/ido-load-delay-nop-tells-mips1-from-mips2.md). Its loop bound held in `$a1` and moved-up `lui`s say `-O2`.

The source change, and the measured result (the app's judge):

| C | `-O1 -mips1` | `-O2 -mips1` | `-O2 -mips2` |
|---|---|---|---|
| saved best (`s32` clears, high word first, `arg1 & 0xFF`) | 2805 | 1660 | 1065 |
| the four pairs as `u64` stores | | 670 | 75 |
| and `arg1 & 0xFF` as `arg1` (a `u8` parameter) | | 480 | 0 |
| plain rewrite: a typed record, `for (i = 0; i < 2; i++)` over `a[i]` and `b[i]` | | 480 | 0 |

decomp-repair's rule `ido_zero_word_pair_u64_store` makes the first step (1065 -> 75), its `mask_to_narrow_cast` the second.

What it teaches about the search: the C at 480 had been kept for three weeks as "a closer attempt under `-O2 -mips1`" and was
exact as it stood under `-O2 -mips2`. Judge a kept attempt under the instruction set the target shows before editing it.

Failed experiments that would otherwise be repeated: dropping m2c's `register`, the `do { } while (0)` fences and the
parameter's `volatile` changed nothing under `-O2 -mips2` once the pairs were `u64` (75 with and without).

What is controlled evidence and what is one function: the table is one function, each row the same source under each
profile. That a 64-bit zero always goes through a register pair in IDO's 32-bit code is read from this target only.
