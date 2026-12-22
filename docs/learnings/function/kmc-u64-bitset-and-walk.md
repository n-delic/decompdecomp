---
title: KMC 2.7.2 u64 bit-set intersection walked by two post-incremented pointers
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 19-instruction N64 leaf that ands a 256-element global mask into its argument. Each pass of the loop has two `lw`
from the destination, two from the source, `addiu` 8 on the source, `addiu` 1 on the counter, two `and`, two `sw`,
and `addiu` 8 on the destination in the branch's delay slot: a `u64` `&=` under `-mgp32`.

The source change, and the measured result before and after (scores, the judge used):

`*dst++ &= *src++;` over `u64 *` pointers with the counter stepped after it (`do { ... } while (++i < N);` or m2c's
goto loop): 245 (m2c's draft) to 0, the app's judge. m2c's two-word spelling also stepped its `s32`-typed source
pointer by 32 bytes (`addiu 0x20`). decomp-repair rule `m2c_word_halves_bitwise_walk`.

Failed experiments that would otherwise be repeated:

Indexed `for (i = 0; i < 0x100; i++) arg0[i] &= D[i];` gave 235 (registers and order). With the halves merged but a
`u64` temporary for the source element: 40. `*dst &= *src; src++;` with the counter stepped first and `dst++` last: 20.
The post-increments in one statement with the counter before it: 20.

What is controlled evidence and what is one function:

One function; the scores above are its variants.
