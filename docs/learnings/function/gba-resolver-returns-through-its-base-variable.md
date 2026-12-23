---
title: gba resolver returns through its base variable
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 58-instruction GBA function ends by resolving a `u16` handle in a `static inline` helper and passing it, with two
stack words, to a call. The target keeps the handle in the register that held the slot's address (`ldr r1, [r1]`,
`ldrh r1, [r1]`, `adds r1, r1, r0`) and copies it to `r0` (`adds r0, r1, #0`) before loading the other arguments.

The source change (app's judge): the helper returned the pointer variable (`return entry;`), score 220: the handle
landed in another register and the copy came after the two stack loads. Returning through the base's variable
(`base = (u32)entry; return (u16 *)base;`) gave 10, and with the offset read into the pointer and a dead bit-16 test
(`entry = (u16 *)(u32)*entry; if ((u32)entry & 0x10000) entry = 0; entry = (u16 *)((u32)entry + base);`) gave 0.
The base read stays in `do { base = *anchor; } while (0);`; without it the same edits gave 40.
The pinned library's `nullable_offset_resolve` reaches 0 from the 220 source by itself.

Failed experiments, all 220 or worse: the helper's return type (`void *`, `u32`, `s32`), an output parameter, the
helper as the call's argument, a second wrapper inline around the call, the call's prototype.

This is one function; the reading that a separate return variable frees the handle's register before the argument
loads is inferred from the output, not from allocation dumps (old_agbcc gives none).
