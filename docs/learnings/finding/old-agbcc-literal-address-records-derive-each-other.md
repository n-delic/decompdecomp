---
title: old_agbcc derives one fixed-address record from another unless each has its own symbol
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA table initialiser (122 instructions) stores four halfwords into each of two records 8 bytes apart and 44 bytes
into a third, all at fixed work-RAM addresses. Compiler: `old_agbcc -mthumb-interwork -O2`.

With literal addresses (`((struct R *)0x030053A8)->m0`, then `...0x030053A0`), the second record's address comes out as
`subs r0, #8` and the registers shift from there. The target's literal pool holds each address and loads each with `ldr`.
Naming each record by its symbol (`extern struct R D_030053A8;`, or `extern u16 D_030053A8[];`) gives the `ldr`s.

Measured with the app's judge, from m2c's draft (1000): the draft's constant-address pointer temporaries folded into
direct members (785), the one misplaced store moved (Go 950), then the symbols: 0. With the symbols but the stores as m2c
ordered them: 245. The literal-address form with everything else right: 950.

Failed on their own: the symbols with the pointer temporaries kept (995); the library's families from the draft (475
children, none better).

Controlled evidence: the variants above on one function. The repair is decomp-repair's
`thumb_fixed_record_member_symbol` rule (#5102).
