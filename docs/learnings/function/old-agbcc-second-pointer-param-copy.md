---
title: old agbcc second pointer param copy
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 92-instruction object state handler (a GBA game). The target copies the object parameter twice at entry
(`adds r4, r0, #0`, `adds r5, r4, #0`), reaches the record through `r4`, and does one later word store through `r5`.

Source change, measured with the app's judge: `Obj *self = o;` as the first declaration and that one store written
`self->m68 = 0x200;` instead of `o->m68 = 0x200;`. 380 without it, 0 with it, nothing else changed. The library's
families (`prove_chain --families all`, 186 children) found nothing below 380.

In the same function: a `u8` field cleared with `&= 0xFE` gives `movs r0, #0xfe`, where a one-bit field cleared gives
`movs r0, #2; rsbs r0, r0, #0` (350 -> 0). The flag byte beside it was written with bit-fields (`movs r0, #0x20; ldrb;
orrs`).

Failed on a 64-instruction handler with the same entry pair: the copy took it to 245, but a second copy in an inline
handle resolve (`adds r0, r1, #0` after the join) stayed missing under every inline, macro, ternary and do-while(0)
spelling tried (215 best, under `agbcc` far worse). One function each: not a rule about when the compiler keeps a copy.
