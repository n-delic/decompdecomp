---
title: m2c's one-expression flag byte store is several one-bit writes (old_agbcc)
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 38-instruction GBA object setup (old_agbcc -mthumb-interwork -O2) has `movs r1, #0x7F; ldrb; ands; movs r2, #1;
orrs; movs r2, #0x10; orrs; strb`: one load, one store, one `orrs` per bit. The m2c draft wrote
`f = (u8) ((0x7F & f) | 1 | 0x10);`, which folds the constants into `orr 0x11`.

Exact (judged, standalone and by the app): three one-bit bit-field stores (`p->b7 = 0; p->b0 = 1; p->b4 = 1;`), or on
the same `u8` member `f &= 0x7F; f |= 1; f |= 0x10;`, or a `u8` temporary updated in those three steps. An `s32`
temporary scored 60.

With it: the run of member stores after a `ldr` of the sub-object pointer is a `static inline` setter taking the first
constant as a parameter (`movs r1, #5` before `movs r3, #0`), and the trailing `bl` to a `_call_via_r1` veneer is
`obj->callback(obj);`.

From the autopilot's saved best (685): the split alone scores 760, then `entry_scheduling_scope` 20 and
`constant_store_local` 0 (prove_chain). No family had the split: decomp-repair
`thumb_byte_masked_or_constants_split` (#4928). `arm_call_veneer_indirect` turns the veneer call into the indirect one.
One function.
