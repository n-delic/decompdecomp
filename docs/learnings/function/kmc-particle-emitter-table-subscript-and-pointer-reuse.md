---
title: kmc particle emitter table subscript and pointer reuse
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 316-instruction particle emitter update (two loops: a list walk updating particles, then four emitters spawning new
ones), gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, judged by the app. The typed rewrite without `-g` scored 3366,
with it 2301.

Changes, in order: `*(f32 *)(table + (x & 0x3E00))` on a byte table written as a subscript of an `f32` table (2301 -> 1335:
the table's address goes into one saved register); the second loop's counter reusing the first loop's list variable
(1040); `p->spin *= k;` before `p->age++;` (355); the first loop reading `p->emitter` into the second loop's emitter
pointer before passing `&e->vel` (0).

Failed: a fresh local for that `p->emitter` read stays at 355; `*(f32 *)` sums in either operand order, or through
`(s32)` casts, stay at 2301.

One function's evidence. Rules: decomp-repair #5108.
