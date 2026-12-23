---
title: A Thumb call loads a member argument before a symbol address when the member sits in a local
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 118-instruction GBA function calling
`f(SYMBOL, obj->member)`, old_agbcc -mthumb-interwork -O2. The target has `ldr r1, [r4, #0x18]` then
`ldr r0, =SYMBOL` before the `bl`; the call written directly loads `r0` first.

The source change, and the measured result before and after (scores, the judge used): `T *m = obj->member;` declared
before the call and `f(SYMBOL, m)`: 300 -> 0 in the app's judge. Rule: decomp-repair `thumb_member_argument_before_address`.
In the same function a search loop had to be a `static inline` helper with its own count guard, a `do`/`while` over a
`u8 *` and a `u8` count (935 -> 300); a `for` with `t->count` in the test scored thousands.

Failed experiments that would otherwise be repeated: the address through a `u8 *` local, a `(void *)` literal or a
`u32` prototype all stay at 300.

What is controlled evidence and what is one function: one function.
