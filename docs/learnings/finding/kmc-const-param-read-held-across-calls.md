---
title: KMC GCC 2.7.2 -g holds a const pointer read in a saved register across calls
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 256-instruction N64 collision impulse
(KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g) reads the three components of a normal pointer parameter once,
keeps them in saved float registers across many calls, and passes the pointer on to vector routines.

The source change, and the measured result before and after (scores, the judge used): reading `n[k]` at each use
through `const f32 *` (the parameter, or only the read: `*(const f32 *)...`) gave the target's load order and
registers: 285 -> 20, and 0 once the matrix helpers were declared to return a pointer or int. m2c's `t = *(f32 *)(n + k);`
locals loaded the values at the assignment; rule `float_param_read_temp_const_inline` writes the const reads.

Failed experiments that would otherwise be repeated: `nx = n[0]` as separate statements (305), the assignment inside
the first product (105), the same three reads through a plain `f32 *` (they reload after every call).

What is controlled evidence and what is one function: one function; the reason (GCC marks a const read unchanging, so
cse keeps it past a call) is read from GCC 2.7's behaviour, not from dumps.
