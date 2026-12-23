---
title: A flag clear after a value-picking switch, written in every arm; a u8 prototype orders the call's argument loads
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 76-instruction GBA state setup: four callback pointers stored as words, four more past offset 0x7C (each `str` then
`adds r1, #4`), a three-way `switch` on a word member that only picks a sound number, a 1-bit field cleared (`movs r0,
#9; negs; ldrb; ands; strb`), then a call `f(kind, &table)` whose result is kept and filled in. old_agbcc
-mthumb-interwork -O2.

The source change, and the measured result before and after (scores, the judge used):

Saved best (m2c casts) 955 on the app's judge. A typed rewrite with the far callbacks as four separate members (not
`*p++`, which writes `stm r1!`) 1925. In the target one arm derives the flag byte's address from the one it already
held (`subs r1, #0x6b`), the others add it to the object: the clear was in each arm (`kind = K; obj->flag = 0;
break;`), merged again by cross-jumping: 60. The last two rows were `adds r0, r2, #0` before the literal load for the
second argument: the callee's first parameter is `u8` (an `s32` local passed to it): 0.

Failed experiments that would otherwise be repeated:

On the typed source, the `u8` prototype alone 1865. `void *` as `u32`, an unprototyped callee, `u8 kind` itself and a
struct symbol for the table all stayed at 60.

What is controlled evidence and what is one function:

One function. The rule `switch_tail_into_arms` (decomp-repair #4996) writes the statement into the arms; from the
typed source `prove_chain.py` then reaches 0 with `constant_local_narrow`.
