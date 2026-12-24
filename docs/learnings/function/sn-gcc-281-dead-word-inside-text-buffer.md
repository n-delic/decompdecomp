---
title: SN GCC 2.8.1 a dead word inside a text buffer is a store through the array
kind: function
compiler: SN GCC 2.8.1
evidence: verified
date: 2026-12-24
---

What the function (or case) looked like and the exact compiler and flags:
An 86-instruction N64 text-drawing handler, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. The target
stores a pointer to a stack word and also passes it in the sixth argument. m2c declares `u8 sp68[0x18];` (sized up to
the saved registers) and `T *sp78;` inside it, assigns `sp78 = temp;` and never reads it, so GCC drops the store.

The source change, and the measured result before and after (scores, the judge used):
`*(T **)(sp68 + 0x10) = temp;` in place of the assignment, the declaration removed: 310 -> 0 (the app's judge). Passing
the value or reading it back both match. Rule `m2c_dead_store_inside_byte_buffer` (decomp-repair #5260).

Failed experiments that would otherwise be repeated:
`T *volatile sp78` scores 11 (stored but not reread) or 550 (reread); `T *sp78[1]` stays 310. No child of the first 400
of 1181 app repair families improved the draft.

What is controlled evidence and what is one function: one function.
