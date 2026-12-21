---
title: IDO -O1: a stepped u16 global is read again by name, not through a local
kind: function
compiler: IDO 5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

A 76-instruction step counter: a `u16` global goes up by one, indexes a halfword table, and the entry 0 of that table is compared with it.
The target keeps the sum in one register (`addiu $t9`; `sh $t9`) and masks it at each read (`andi $t0, $t9, 0xffff`; `andi $t5, $t9, 0xffff`).

m2c's `t = G + 1; G = t; v = T[t & 0xFFFF]; if (T[0] == (t & 0xFFFF))` gives 565. Two statements on the global, everything read by name,
give 0 (app's judge):

    G++;
    v = T[G];
    if (T[0] == G) {

What does not work: `v = T[++G];` 685 (the sum is loaded, copied and the global loaded again), `v = T[G += 1];` 60 (one `lui $at` and the
shift exchanged), the assignment inside the subscript with a `u16` local 320.

decomp-repair rule `global_step_local_to_global` (565 -> 0 in one child). One function.
