---
title: a call through _call_via_rN drafted as a direct call to the thunk's address
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-04
---

A GBA game, an 18-instruction callback dispatcher saved at 10: two register rows, `ldr r1, [r0]; cmp r1, #0` in the
target against `ldr r0, [r0]; cmp r0, #0` in the draft, with the same `bl`.

The `bl sub_X` in the disassembly goes to libgcc's `_call_via_r1` (`bx r1`). The function list names the thunk
`_call_via_r1`, but the callers' assembly keeps the address name, so m2c drafted a direct call `sub_X(arg0)` that
only tested the pointer. (m2c itself reads `bl _call_via_rN` as `blx rN`.)

The source change: `if (*(s32 *) ADDR != 0) { sub_X(arg0); }` written as a call through a function pointer read from
`ADDR`. Score 10 -> 0 (the app's judge). Passing the tested value as a second argument of `sub_X` also scores 0, but is
not what the code does.

decomp-repair `arm_call_veneer_indirect` writes the call through the `if`'s condition, or through what the statement
just before stored (`self->cb = f; sub_X(self);`), with leading parameters passed to a call that had none. Measured
from the saved bests with the isolated judge: this function and four more of 8 to 22 instructions go 10 -> 0. Five
others saved at 20 (two stores of function addresses, then the call) get the call right and stay at 20 on
`movs r1, #0x17; movs r3, #0` in the other order before three byte stores; `constant_store_local`, run on that child,
takes all five to 0 (a two-step chain).

Not covered: an unconditional call through a pointer that is loaded and not stored (m2c drops the load, so the source
has no pointer to call through). Naming the thunks in the assembly given to m2c would cover it.

The measurements for the other nine functions are isolated-judge evidence; only the 18-instruction one was submitted.
