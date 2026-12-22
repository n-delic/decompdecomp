---
title: lui %hi(D); or; addiu %lo(D) is (x | 0x80000000) + K, not m2c's x | &D
kind: finding
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
families: kseg0_or_offset_split
---

What the function (or case) looked like and the exact compiler and flags: a 22-instruction N64 leaf, KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2`, that walks 16-byte records from a physical address, setting a flag bit in each
halfword and rewriting the next halfword, until a record's end bit. The target starts
`lui $v0, %hi(D_80000008); or $a0, $a0, $v0; addiu $a0, $a0, %lo(D_80000008)`. The splitter named the pair as a
symbol, and m2c folded the hi/lo pair across the `or` into `var_a0 = arg0 | (s32) &D_80000008;`, which is not the
value the code computes (`arg0 | 0x80000008`, against `(arg0 | 0x80000000) + 8`).

The source change, and the measured result before and after (scores, the judge used): `var_a0 = (arg0 | 0x80000000)
+ 8;` (the KSEG0 bit set on the physical address, then the member offset added). GCC emits the `or` with the high half
and the `addiu` after it; `x | &D` builds the whole address first (`lui; addiu; or`), so the saved best had one extra
row before the `or` and one missing after it. 200 -> 0 with this one edit, confirmed by the app's judge (linked bytes
identical); the scaffolding the search had added (a `do { } while (0)` fence, a goto loop) did not need removing.
decomp-repair rule `kseg0_or_offset_split` makes the edit when the target's `addiu ..., %lo(D_8000XXXX)` reads the
`or`'s result (low halves 0x0001..0x7FFF only).

Failed experiments that would otherwise be repeated: the Deep Permuter and autopilot left it at 200; the existing
`kseg0_address_symbol` family is the reverse direction (literal KSEG0 reads written as symbols) and makes no child here.

What is controlled evidence and what is one function: one function. Why the order differs (the `or` and the `addiu`
are separate RTL operations on `(x | hi) + lo`, while `x | &D` makes the symbol's address one constant first) is read
from the output, not from the compiler source.
