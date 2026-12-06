---
title: negated flag mask early return
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 6-instruction N64 list lookup (KMC gcc 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): `lw $v1, 4($a0); addiu $v0, $a0, 4;
sltu $v1, $zero, $v1; negu $v1, $v1; jr $ra; and $v0, $v0, $v1`. m2c printed it as
`temp = temp2 & -(M2C_FIELD(arg0, s32 *, 4) != 0); return temp;`, which scored 25 (register rows only: the flag in
`$v0`, the address in `$a0`).

The source change, and the measured result before and after (scores, the judge used):

`if (M2C_FIELD(arg0, s32 *, 4) != 0) { return temp2; } return 0;` (or with the pointer written out:
`void **p = arg0 + 4; if (*p != 0) return (s32) p; return 0;`): 25 -> 0 in the app's judge. Hypothesis: the early
return makes the address the return value's own pseudo, so it is computed into `$v0` and the `and` ties to it.
decomp-repair `negated_flag_mask_return` writes it.

Failed experiments that would otherwise be repeated:

All 25: the mask with the operands swapped, `if (C) { temp = temp2; } else { temp = 0; }`, `temp = 0; if (C) temp = temp2;`,
the ternary `return C ? p : 0;`, `if (*p == 0) return 0; return p;`, and `if (!(C)) { return 0; } return temp2;`.
`prove_chain.py --families all` found no child under 25 (90 children).

What is controlled evidence and what is one function:

One function; the variants above were each judged once against it.
