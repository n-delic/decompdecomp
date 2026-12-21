---
title: Small matches under KMC -g can hide a game built with SN GCC 2.7.2 (sn-n64-272-0006)
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game whose project default is `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. 323 matched functions had the same
profile with `-g` added, and that read as "this stretch was built with -g". It was not: `-g` only leaves the epilogue's
delay slot empty (`addiu $sp, $sp, N; jr $ra; nop`), which SN GCC 2.7.2 does without any flag. A function too small to
show another difference, such as an 8-instruction wrapper around one call, is exact under both.

Two rows that KMC `-g` did not produce from any spelling tried, and SN 0004/0006 do:

- **a constant copied from the argument register that already holds it**: `addiu $a0, $zero, 1; ...; addu $v0, $a0,
  $zero; jal; sh $v0, 0x60($s0)` for `obj->id = 1; obj->h = f(1, x);`. KMC writes `addiu $v0, $zero, 1`;
- **a global array indexed by a parameter with its address built in a register**: `lui $v0; addiu $v0; sll $a1, $a1, 1;
  addu $a1, $a1, $v0; lh $a1, 0($a1)` for `table[i]`. KMC writes `lui $at; addu $at, $at, $a1; lh $a1, %lo(table)($at)`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, equivalent plain C (m2c's draft and a struct-typed copy of it, which tie wherever both were judged), `-G0 -mips3 -mgp32 -mfp32 -O2`:

| compiler | 31-instruction object constructor | 13-instruction table lookup |
| --- | --- | --- |
| gcc-2.7.2-kmc | 360 | 825 |
| gcc-2.7.2-kmc -g | 200 | 665 |
| sn-n64-272-0001 | 200 | 665 |
| gcc-2.8.1-pm | 160 | 825 |
| sn-n64-281 | 160 | 160 |
| sn-n64-272-0004 | 0 | 0 |
| sn-n64-272-0006 | 0 | 0 |

`-g` changed nothing under any of the SN compilers, and `-mips2` gave the same two zeros. The constructor needed no
source change at all: m2c's draft was exact. The lookup needed its first parameter passed through and the table declared
`extern s16 table[]`. Both were then applied per function through a `compiler_experiments` trial and `suggest`, and the
app recorded them as matched.

The coordinating session scored 516 of the project's open saved bests as they stood, with the local judge: 65 exact under
`sn-n64-272-0006`, 24 under `-0004`, none under KMC `-g`. So of the two builds, try 0006 first.

What to do: when most matches in a project are tiny and need KMC `-g`, judge a few of the open saved bests under
`sn-n64-272-0006` and `-0004` before changing any C. Score the machine draft too, not only a saved best that a search
bent towards the wrong compiler.

Failed experiments that would otherwise be repeated:

Under KMC `-g`, sixteen spellings of the constructor's constant (a local, a narrow local, a prototype with `s16`, the
assignment as the argument, the field read back, an enum, a bit-field, an inline helper) all stayed at 200, except a
reused parameter at 210; sixteen of the lookup's table access (pointer local, structure, record array, inline helper)
stayed at 665 or worse.

What is controlled evidence and what is one function:

The table is one C source per function with only the compiler changed, so the compiler decides those rows. The survey is
one project. That `reload_cse_regs`, which the KMC build lacks, writes the copied constant is a hypothesis: no dump
was read.
