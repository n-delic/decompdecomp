---
title: A column of a 2D word member array cleared through the row walker keeps the member's addiu apart from the store: only a record member subscript gives it (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 290-instruction N64 wheel-suspension update of a racing game (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2) starts by
clearing a `s32 [4][3]` member at 0xB8 of the car record column by column:
`for (i = 0; i < 3; i++) for (j = 0; j < 4; j++) car->mB8[j][i] = 0;`. The target walks the rows itself and forms the
member's address apart from the store: `sll $a1, $s0, 2; move $v1, $s2; L: addiu $v0, $v1, 0xb8; addu $v0, $a1, $v0;
sw $zero, 0($v0); ...; addiu $v1, $v1, 0xc`. m2c drafts it as a `goto` walker,
`*(s32 *)((i * 4) + (p + 0xB8)) = 0; p += 0xC;`.

The source change, and the measured result before and after (scores, the judge used):

With the rest of the function exact, only the store's spelling changed (fast_judge, the function's own profile):
`car->mB8[j][i]` with a record type, or a padded record view `((struct { u8 pad[0xB8]; s32 m[1][3]; } *) car)->m[j][i]`
(any row count): 0. Every spelling by byte arithmetic: 255, one instruction short, because combine folds the 0xB8 into
the store (`sw $zero, 0xb8($v0)`).

Failed experiments that would otherwise be repeated:

All 255: `*(s32 *)((s8 *)car + j * 0xC + i * 4 + 0xB8)` and three other orders of the terms; `((s32 (*)[3])((s8 *)car +
0xB8))[j][i]`; `(*(s32 (*)[4][3])((s8 *)car + 0xB8))[j][i]`; `((s32 *)((s8 *)car + 0xB8 + j * 0xC))[i]`; a row reached by
byte stride, `((struct { u8 pad[0xB8]; s32 m[1]; } *) ((s8 *) car + j * 0xC))->m[i]`. m2c's walker kept with the store
as a padded record (`((struct { u8 pad[0xB8]; s32 m[1]; } *) p)->m[i]`): 330. `M2C_FIELD(car, s32 *, j * 0xC + i * 4 +
0xB8)`: 370. So the row length has to be a word count of a 2D member array (0xC / 4 = 3), which a JSON rule cannot
compute: decomp-repair request 1797979678-5440, extending 1797923943-5419 (the same member walked row-major).

What is controlled evidence and what is one function:

Controlled: one function, every other line exact, one store respelled at a time. Same shape as
member-array-rows-addu-order (an array member of a structure changes the address arithmetic where casts to arrays do
not), here for the member's offset rather than the `addu` order. Why combine keeps the COMPONENT_REF's sum apart was not
traced in the dumps (hypothesis: the member's address is a separate giv of the row walker).
