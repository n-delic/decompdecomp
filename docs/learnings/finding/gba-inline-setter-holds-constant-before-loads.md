---
title: GBA: a constant held in a register before the loads is an inline setter's parameter
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 128-instruction screen routine of a GBA game (`old_agbcc -mthumb-interwork -O2`). The target loads `movs r2, #0x1F`
before it reads two words of a global record, and stores r2 to two adjacent bytes much later. A second place loads
`movs r2, #0x1F; movs r1, #0` and then stores r1 to a halfword and r2 to the same two bytes.

The source change, and the measured result before and after (scores, the judge used):

- Stores written in place: 2485 (app's judge, standalone).
- Three `static inline` helpers, the record first and the constant next, so the constant gets its register before the
  later arguments are read: `restore(s, v, a, b)` (guarded stores, then the pair) and `fadeSet(s, v, z)`: 2220.
- A dead `if (running) running = 0;` after the key-wait loop, so the later zero is not the loop flag's register: 10.
- The key register read directly in each test (`D & 0xC || D & 1 || D & 2`), not through a `u16` local: 0.

From the in-place version the existing families stop at 460 (`thumb_wait_flag_dead_reset`, `pure_temp_inline`); from
the helper version the same two reach 0.

Failed experiments that would otherwise be repeated:

`u32` or `int` for the key local: 3755. A `volatile` read of the key register: 435. The three tests as an
`else if` ladder: 440.

What is controlled evidence and what is one function:

One function, so an observation. The helper step is on the repair list (1798065181-2b4b).
