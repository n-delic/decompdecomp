---
title: a handle resolve whose doubled null test the target keeps (cmp r1, #0 twice around the base load)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 98-instruction GBA object update. The target reads `adds r0, rN, #0x84; ldr r1, [r0]; cmp r1, #0; beq; ldr r0, =BASE;
ldr r0, [r0]; cmp r1, #0; beq; ldrh r1, [r1]; adds r1, r1, r0`. A C resolve with two tests of the same pointer loses
the inner one: the second cse pass (`-fno-rerun-cse-after-loop` keeps it) knows the handle is nonzero.

The source was an inlined resolver: the base read after the outer test, a dead `if ((u16)(u32)entry & 0x10000)
entry = 0;` before the inner test (always false; its label stops cse), and the same test after the halfword load (stops
combine folding the load into the add, which otherwise puts the halfword in r3). Both compile to nothing. With the
m2c draft: 600 -> 260 with decomp-repair rule `thumb_handle_resolve_retest_guard` (#4946), then
`symbol_arg_local_inline` and `explicit_loop_backedge` (two `do {} while (0)` around the callback calls) -> 0. A
typed rewrite with the same resolver: 840 with a plain resolver, 0 with both dead tests and the two loops.

Failed experiments that would otherwise be repeated: ternary and if/else spellings of the outer test, `(u32)p > 0`,
do-while wrappers around the test, `-fno-gcse`/`-fno-thread-jumps`/`agbcc` (all keep one test); `volatile` on the
outer read keeps both tests but leaves a second load (395 at best); `(u32)p & 0x10000` without the `(u16)` cast is not
folded across blocks and leaves the test in the output.

One function; at least 16 open functions in the same game have the same instruction pattern.
