---
title: lui, addiu %lo, then a load at 0 is a global read as element 0 of an array
kind: finding
compiler: IDO 5.3, -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function looked like and the exact compiler and flags: an N64 racing game's menu-state function (198 instructions),
IDO 5.3 `-g3 -O1 -mips1`. It tests a pad's buttons twice: `if ((D_X & 0x8000) == 0x8000 && ...)`, with `extern u16 D_X;`.
The draft loads the global as `lui $t9, %hi(D_X); lhu $t9, %lo(D_X)($t9)`. The target has
`lui $t9, %hi(D_X); addiu $t9, $t9, %lo(D_X); lhu $t8, 0($t9)`, one more instruction at each read (score 650).

The source change, and the measured result before and after: `extern u16 D_X[];` and `D_X[0]` at each read. IDO -O1 forms
the address of an array before indexing it, even with a constant index of 0: 650 -> 0. `M2C_FIELD(D_X, u16 *, 0)` with
`extern u8 D_X[];` is also 0. The global is the first record of a pad array, so the array is the true type.

Failed experiments that would otherwise be repeated: `((u16 *) D_X)[0 * 3]`, `*(u16 *) &D_X` and a `volatile` read keep the
scalar's folded `%lo` load.

What is controlled evidence and what is one function: one function matched (the judge, recorded at 0). The lift step `arr0`
(a scalar extern that is read becomes an array, and each read becomes `[0]`) is the general form; other functions here
already read neighbours of the same global as `M2C_FIELD(array, T *, k)`.
