---
title: A float assembled byte by byte into a word stored after every step (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 130-instruction record reader (N64). The target loads four bytes (`lbu; addiu`, four times), then stores the same
stack word after every shift-and-add with no reload, reads it with `lwc1` and has the last `addiu` of the pointer in
the following jump's delay slot.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. `volatile u32 bits;`, each byte in a `u32` local (the last read without `++`), then
`bits = b0; bits = b0 += b1 << 8; bits = b0 += b2 << 16; bits = b0 += b3 << 24;`,
`do { value = *(f32 *) &bits; } while (0); data++;`: 1440 to 0. decomp-repair rule `float_bytes_volatile_word_steps`.

Failed experiments that would otherwise be repeated:

Without `volatile` (plain word, union, `f32` cast store, pointer to the word) flow deletes the three earlier stores
(300). A volatile `bits += ...` reloads the word (995). Without the `do {} while (0)` the last pointer step is
scheduled before the shifts (160), wherever it is written.

What is controlled evidence and what is one function:

One function; the edit list is measured, the reasons (dead store deletion in flow, loop notes holding the scheduler)
are hypotheses not checked in the compiler source.
