---
title: a table's hand-written entries and its loop share one counter (SN GCC)
kind: function
compiler: SN64 2.81 -G0 -mips3 -O2
evidence: observation
date: 2026-12-24
---

A 128-instruction N64 menu set-up: three records of a 16-byte table are filled by hand, then a loop fills entries 3..8.
The target stores a `1` through `$a0 = &T[1]` and reloads the constant, and keeps copies of constant registers
(`move $t1, $v0`), none of which constant subscripts give.

The source was one counter: `i = 0; T[i].a = ..; ..; i++; T[i].a = ..; i++; ..; i++;` then the loop on `i`, with the
loop's test at its head (`for (;;) { if (i < 9) { ..; i++; continue; } break; }`). Judged in the app's isolated judge:

- constant subscripts, plain `for`: 3850; with the unrotated loop: 3335.
- shared counter, plain `for (; i < 9; i++)`: 380.
- shared counter and unrotated loop: 0 (`loop_else_break` makes that loop from the 380 source).

No library family writes the counter step; it is on the repair list (1798072827-4003). One function, not a controlled test.
