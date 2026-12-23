---
title: m2c drops a handle resolve that is only a second argument (GBA)
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 50-instruction GBA state function, `old_agbcc -mthumb-interwork -O2`. The m2c draft kept an empty
`if (handle != NULL) { }` and a one-argument call. The target keeps `r1 = *handle + base` live to the `bl`
(`ldr r1; ldr r0; ldr r1,[r1]; ldr r0,[r0]; cmp r1,#0; beq; ldrh r1,[r1]; adds r1,r1,r0`), and the callee's
matched C takes two arguments.

The source change (app judge): a typed rewrite with a static inline resolver whose result is the callee's
second argument, 2165 -> 230; `flags |= 4` as a one-bit field, -> 30; the byte stores through an inline setter
with an `int` value, -> 10; a dead `u16 & 0x10000` test in the resolver (`ldrh r1` instead of `r2`), -> 0.

Failed: no child of 761 from `prove_chain.py --families all` improved the raw draft. From the typed rewrite
the library reaches 0 alone (`byte_mask_bitfield`, `store_value_lifetime`, `nullable_offset_resolve`).

What is controlled evidence and what is one function: one function; the dead test is scaffolding.
