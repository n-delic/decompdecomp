---
title: A guarded handle resolve that tests the handle twice (unsolved)
kind: experiment
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

Target shape, seen in about 30 open functions of one GBA game and in none of its matched ones: an outer
`if (self->handle)` around a resolve that tests the handle again, `ldr r3, [r0]; cmp r3, #0; beq; ldr r0, =BASE;
adds r4, r3, #0; ldr r0, [r0]; cmp r4, #0; beq; ldrh r4, [r4]; adds r4, r4, r0; b`, else `movs r4, #0`. The inner
`beq` lands on the then-arm's own `b` over the else arm.

On a 50-instruction case (the app's judge, `old_agbcc -mthumb-interwork`): read the handle once into `u16 *h`; under
`if (h)`, `anchor = &base_word; p = (u32) h; do { base = *anchor; } while (0); if (p) { p = *(u16 *) p;
if (p & 0x10000) base = 0; p += base; }`, else `p = 0`.

- `-O2`: 955 (the inner test is folded away).
- `-O2 -fno-rerun-cse-after-loop`: 15 (the inner `ldrh` register and the branch target).
- `-O2 -fno-rerun-cse-after-loop -fno-gcse`: 10. Only the branch target is left.

A 130-instruction case with the same shape reaches the same single row (10) from a `static inline` resolve helper, at
`-O2` with or without either flag. So the flags keep the inner test for one spelling; they are not what the branch needs.

The branch: no spelling moved it (inner test as `while`/`for`/`switch`/`goto`/`do` forms, else arms, ternaries, outer
loops with `break`, `__builtin_expect`, returning inline helpers), nor did agbcc, `-O1`, `-O3`,
`-fno-thread-jumps`, `-fno-cse-follow-jumps`, `-fno-cse-skip-blocks` or `-g`. `follow_jumps` in this compiler's
`jump.c` (nearest public source) declines after reload only when something sits between the label, the `b` and its
barrier. One lead: with a `static inline` helper that takes `&self->handle` and returns the resolved value, the inner `beq`
lands on the copy of the result just before the `b` (230 on the 50-instruction case). Retyping the helper's local and
return value did not reach the target (225 at best; where the `beq` lands in those was not checked).

How far the flag is established: of the game's 678 matched functions, 1 uses `-fno-rerun-cse-after-loop`; with it
added, 628 of the other 677 stay exact and 49 do not. A per-function setting at most, never the project's default.
