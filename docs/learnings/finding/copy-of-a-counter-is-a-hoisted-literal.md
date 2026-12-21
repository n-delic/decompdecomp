---
title: a copy of a counter made before a loop is a literal the loop pass hoisted
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 66-instruction N64 list check: a counter starting at 1 walks linked nodes, each node's kind is compared with 0 and 1,
and a changed checksum returns `counter | 0x8000`. The profile in force was `sn-n64-272-0004 -G0 -mips3 -O2 -mgas -meb
-mhard-float`; the function was built with 0006 and the same flags.

The target copies the counter's register into another saved register (`addu $s3, $s1, $zero`) between two constants
hoisted out of the loop (`lui/ori $s2, 0xFACEFACE` and `lui $s4, %hi(string)`). m2c wrote that register copy as C: `mark =
count;` before the loop and `kind == mark` in it. 42 attempts moved the copy about; it always came out too early, in
the prologue's saves.

The rule, read in the dumps (`passes.py --save`): the source is `kind == 1`. loop.c hoists `(set (reg) (const_int 1))` to
the preheader in its place among the loop's other constants (`.loop`: insns 161, 163, 165); it is still `const_int 1` in
`.cse2` and `.lreg`, and `.greg` has `$s3 = $s1`, because reload finds the counter's register already holding 1. A copy
written in C is a user variable set before the loop, so the loop pass hoists nothing for it and the move stays with the
statements at the head. So a register copy that sits *between hoisted constants* is a literal, not a variable.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` with `--toolchain` and `--replace-flags`; the 0 confirmed by an exact `compiler_experiments` trial and
`suggest`.

| source | 0004 | 0006 |
|---|---|---|
| saved best (`mark = count;`) | 150 | 90 |
| `kind == 1`, `mark` dropped | 60 | 0 |

The compiler and the edit are each needed: under 0004 the literal leaves one argument load scheduled before the
`addiu $a0` instead of after it.

What did not work: the copy before or after the pointer's setup under 0006 (90 both), inside the loop (367), the counter
itself in the compare (367), an early `if (p == NULL) return 0;` (2392), the string's address in a local (610); these are
earlier agents' notes. All 316 children
prove_chain scored with the pinned library under 0006, and the 269 distinct children of the library's 2,418 other
registered repairs that day, stayed at 90 or worse. (`decomprepair propose` without `--only` runs only the 372 older
families; name the registry's modules with `--only` before saying the library has no answer.)

decomp-repair family (and its pull request), or why there is none: `constant_local_restore`, extended (decomp-repair
#3831). It made this edit only for `mark = 1;`; now a copy counts too, when the copied local's last write before it is a
literal in the same straight run of statements. Run on the saved best it gives one child, the exact source.
