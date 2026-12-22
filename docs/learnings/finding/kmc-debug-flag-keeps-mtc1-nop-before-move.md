---
title: A nop after mtc1 before a move is -g, and it needs the do-while(0) fence gone (KMC GCC 2.7.2)
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 6-instruction N64 leaf that zeroes a 2D float vector and returns its argument. The target is `mtc1 $zero, $f0;
nop; move $v0, $a0; swc1; jr $ra; swc1`: a `nop` after `mtc1` although the next instruction is a `move` that does not
read `$f0`. Without `-g` the assembler writes no such `nop` there. Profile: `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32
-O2`, plus `-g`.

The source change, and the measured result before and after (scores, the judge used):

The saved best held the zero local inside `do { } while (0);` (score 60 with or without `-g`: the fence puts the
`move` before the `mtc1`). Fence opened, without `-g`: 100 (the `nop` is missing). Fence opened, with `-g`: 0, exact,
app judge. A sibling 3D zeroer of the same game scored 0 the same way in the isolated judge.

Failed experiments that would otherwise be repeated:

Without `-g`, no spelling produced the `nop` (chained assignment, struct members, `register`, inline helpers).
SN GCC 2.7.2 and gcc-2.8.1 profiles without `-g` scored 100 at best.

What is controlled evidence and what is one function:

One function matched and one sibling checked. The `nop` rule is what these two show; its cause in the assembler was
not read in the source (hypothesis: the `-g` line directives make gas emit the delay early).
