---
title: a flag byte reloaded at every test (inline helpers taking the object) and a bit toggle kept in the constant's register
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

Two GBA object updates, `old_agbcc -mthumb-interwork -O2`, on top of the doubled handle resolve
(agbcc-doubled-handle-test-dead-bit16.md).

A 136-instruction one reloads `o->sprite->flags` before each of three button tests (`movs r0, #1; ldrb rN, [r3, #0xc]`).
Through a `Spr *` local, gcse keeps the byte in a saved register (`push {r4, r5, r6, lr}`, 3215). Inline helpers that
take the object and read `o->sprite->flags` themselves, with the sprite local assigned only after the tests, give the
reloads: 2615 -> 275.

Its bit toggle (`movs r0, #9; rsbs; ands r0, r1; strb r0`) needs the constant first:
`{ s32 m = -9; m &= o->flags; o->flags = m; }`, and the same with 8 and `|=` in the other arm: 15 -> 0.
`o->flags &= ~8` builds 0xF7. decomp-repair `thumb_flag_update_constant_first` (#4950) writes it.

A 138-instruction one with the toggle in two inline helpers took the value through `u8 *p = &e->flags` before loading
the constant (1035 -> 735), and `goto_paths_written_out` then `byte_mask_bitfield` closed the last register rows
(210 -> 0).

Failed experiments that would otherwise be repeated: `volatile` on the flag byte (reloads, but reorders the rest),
`(s32)` bit-field views of it, `do {} while (0)` around the helper bodies.
