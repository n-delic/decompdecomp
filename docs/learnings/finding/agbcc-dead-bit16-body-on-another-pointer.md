---
title: the dead bit 16 test's body can zero another pointer local to keep a register
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-24
---

A GBA function (358 instructions) resolves a relocation handle into a pointer that lives across calls
(`ldrh r7, [r7]; adds r7, r7, r0`) and keeps a second copy of its own parameter in `r5`.

Source change, scored with the app's judge on the function's own profile. `child = (T *)(*(u16 *)child + base);`,
or the same split into two statements, scores 10: the halfword loads into a scratch register (`ldrh r1, [r7]`).
Adding `if ((u16)(u32)child & 0x10000) child = 0;` between the two statements fixes the load but swaps two saved
registers (100). The same test with the parameter's copy as its body, `self = 0;`, is exact (0). The condition is
never true after `ldrh`, so the program is unchanged.

Failed experiments: `base = 0` or `actor = 0` as the body (100), `handle = 0` (125), an empty body (10),
`(u32)child > 0xFFFF` (3940).

Controlled: the variants above, one function. See also
[the two-statement dead test](gba-two-statement-handle-resolve-dead-test.md).
