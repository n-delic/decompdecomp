---
title: A literal loop bound kept as `cmp rN, #1; bcc` is a count passed to an inline (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 30-instruction GBA frame wait loop (jackiechandh sub_080048C4). Its inner loop runs once and the target keeps
`adds r4, #1; ...; cmp r4, #1; bcc`.

`for (j = 0; j < 1; j++)`, `do { } while (++j < 1)`, `j <= 0`, `while (1) { if (j >= 1) break; }` and goto spellings all
compile to `cmp r4, #0; beq` (score 350 in an otherwise exact source). A local `u16 n = 1` bound scored 945 and 1340, a
`volatile` counter 3925. Passing the bound through a static inline function is exact: `static inline void W(u16 n) { u16 j;
for (j = 0; j < n; j++) sub_0801E2D8(); }` called `W(1)`, or `while (j < inline_bound(1U))` with an inline that returns
its argument (0). An `int` parameter or return type gives 200.

The other edit: m2c's `if ((u32) n > 0U)` ahead of a goto loop is `if (i < n)` with `i` just zeroed (`cmp r5, r6; bhs`,
not `cmp r6, #0; beq`). The draft scored 700, each edit alone 350, both 0.

Repairs: decomp-repair `thumb_literal_bound_inline_value` and `zeroed_counter_unsigned_guard` (now ARM too), PR
RetroReversing/decomp-repair#4918. One function; the fold itself was measured across the spellings above.
