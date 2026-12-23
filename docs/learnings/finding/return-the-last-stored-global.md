---
title: a void-looking matrix pop returns the global it stores last
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 22-instruction N64 function that pops `n` matrices: it adds one to a counter, subtracts `n * 0x6C` from a stack-top
global and `n` from a depth global, ends `sw $v0, %lo(top)($at); jr $ra; nop`, and no caller reads `$v0`.
KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the empty `jr $ra` slot is `-g`).

Source change: `void f(s32 n)` to `s32 f(s32 n)` with `return top;` after the three plain compound assignments.
Judge score under `-O2 -g`: void 965, with the return 0. Under plain `-O2`: 1210 and 160.

Why it matters: the return keeps `$v0` wanted for the stack top at the end, so the multiply takes `$v1` and the
loads and stores interleave as in the target. Spellings of the `void` form did not reach 0: statement order, the
multiply in a local, struct-pointer types, `volatile` (best 455 even with `-fno-expensive-optimizations` added,
65 with the counter's increment also split through a local).

Controlled: one function. The library rule is `void_returns_last_stored_global` (decomp-repair #4752).
